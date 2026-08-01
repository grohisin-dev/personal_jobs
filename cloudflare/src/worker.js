import { fetchAllSources } from "./scrapers.js";

const JSON_HEADERS = { "Content-Type": "application/json; charset=utf-8" };
const STATUSES = new Set(["opened", "applied", "interview", "offer", "rejected"]);
const encoder = new TextEncoder();
const PBKDF2_ITERATIONS = 100000;

function json(payload, status = 200, headers = {}) {
  return new Response(JSON.stringify(payload), { status, headers: { ...JSON_HEADERS, ...headers } });
}

function cookie(request, name) {
  const match = request.headers.get("Cookie")?.match(new RegExp(`(?:^|;\\s*)${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

function hex(bytes) { return [...new Uint8Array(bytes)].map(value => value.toString(16).padStart(2, "0")).join(""); }
function fromHex(value) { return Uint8Array.from(value.match(/../g) || [], byte => Number.parseInt(byte, 16)); }
function randomToken(size = 32) { const bytes = crypto.getRandomValues(new Uint8Array(size)); return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
async function sha256(value) { return hex(await crypto.subtle.digest("SHA-256", encoder.encode(value))); }

export async function passwordHash(password, salt = crypto.getRandomValues(new Uint8Array(16))) {
  const key = await crypto.subtle.importKey("raw", encoder.encode(password), "PBKDF2", false, ["deriveBits"]);
  const digest = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: PBKDF2_ITERATIONS }, key, 256);
  return `${hex(salt)}:${hex(digest)}`;
}

export async function passwordMatches(password, stored) {
  const [salt, expected] = stored.split(":");
  if (!salt || !expected) return false;
  const actual = (await passwordHash(password, fromHex(salt))).split(":")[1];
  if (actual.length !== expected.length) return false;
  let difference = 0;
  for (let i = 0; i < actual.length; i++) difference |= actual.charCodeAt(i) ^ expected.charCodeAt(i);
  return difference === 0;
}

async function currentUser(request, env) {
  const token = cookie(request, "session");
  if (!token) return null;
  return env.DB.prepare(`SELECT users.id, users.name, users.email FROM sessions
    JOIN users ON users.id=sessions.user_id WHERE token_hash=? AND expires_at>?`)
    .bind(await sha256(token), new Date().toISOString()).first();
}

async function requireUser(request, env) {
  const user = await currentUser(request, env);
  return user || json({ error: "Please sign in." }, 401);
}

async function authResponse(env, user, status = 200) {
  const token = randomToken(), expires = new Date(Date.now() + 30 * 86400000).toISOString();
  await env.DB.prepare("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)")
    .bind(await sha256(token), user.id, expires).run();
  return json({ user }, status, { "Set-Cookie": `session=${token}; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=2592000` });
}

export function buildJobsQuery(search, userId) {
  const clauses = [], values = [userId];
  const add = (sql, ...params) => { clauses.push(sql); values.push(...params); };
  if (search.get("from")) add("jobs.posted_at >= ?", search.get("from"));
  if (search.get("to")) add("jobs.posted_at <= ?", search.get("to"));
  if (search.get("q")) { const term = `%${search.get("q")}%`; add("(jobs.title LIKE ? OR jobs.company LIKE ? OR jobs.location LIKE ?)", term, term, term); }
  const sourceGroups = {
    crawler: ["jobs.source IN ('Company careers','Lever','Ashby')"],
    linkedin: ["jobs.source = ?", "LinkedIn"],
    remote: ["jobs.source = ?", "Remote OK"],
    direct: ["jobs.source LIKE ?", "Direct ATS · %"]
  };
  const sourceGroup = sourceGroups[search.get("source")];
  if (sourceGroup) add(sourceGroup[0], ...sourceGroup.slice(1));
  const experience = parseInteger(search.get("experience"));
  if (experience !== null) add("jobs.experience_min IS NOT NULL AND jobs.experience_min <= ? AND (jobs.experience_max IS NULL OR jobs.experience_max >= ?)", experience, experience);
  const min = parseInteger(search.get("exp_min")), max = parseInteger(search.get("exp_max"));
  if (min !== null && max !== null) {
    const overlap = "jobs.experience_min <= ? AND (jobs.experience_max IS NULL OR jobs.experience_max >= ?)";
    add(search.get("include_unspecified") !== "false" ? `(jobs.experience_min IS NULL OR (${overlap}))` : `(${overlap})`, max, min);
  }
  const where = clauses.length ? ` WHERE ${clauses.join(" AND ")}` : "";
  return { sql: `SELECT jobs.*, applications.status AS application_status FROM jobs
    LEFT JOIN applications ON applications.job_id=jobs.id AND applications.user_id=?${where}
    ORDER BY jobs.posted_at IS NULL, jobs.posted_at DESC, jobs.id DESC`, values };
}

function parseInteger(value) { return /^\d+$/.test(value || "") ? Number(value) : null; }
async function body(request) { try { return await request.json(); } catch { return {}; } }

async function applicationSummary(env, userId) {
  const [countsResult, rowsResult] = await env.DB.batch([
    env.DB.prepare("SELECT status, COUNT(*) AS count FROM applications WHERE user_id=? GROUP BY status").bind(userId),
    env.DB.prepare(`SELECT applications.status,applications.updated_at,jobs.title,jobs.company,jobs.url
      FROM applications JOIN jobs ON jobs.id=applications.job_id WHERE applications.user_id=?
      ORDER BY applications.updated_at DESC LIMIT 50`).bind(userId)
  ]);
  return { counts: Object.fromEntries(countsResult.results.map(row => [row.status, row.count])), applications: rowsResult.results };
}

async function runRefresh(env) {
  let runId;
  try {
    const started = await env.DB.prepare("INSERT INTO scrape_runs(started_at,status) VALUES(?,'running')").bind(new Date().toISOString()).run();
    runId = started.meta.last_row_id;
  } catch { return false; }
  try {
    const { jobs, warnings } = await fetchAllSources(env.JLA_API_KEY, env.CAREER_PAGE_SEEDS);
    const sql = `INSERT INTO jobs(source,external_id,title,company,location,posted_at,url,description,experience_min,experience_max,scraped_at)
      VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source,external_id) DO UPDATE SET title=excluded.title,
      company=excluded.company,location=excluded.location,posted_at=excluded.posted_at,url=excluded.url,
      description=excluded.description,experience_min=excluded.experience_min,experience_max=excluded.experience_max,scraped_at=excluded.scraped_at`;
    for (let offset = 0; offset < jobs.length; offset += 75) {
      await env.DB.batch(jobs.slice(offset, offset + 75).map(job => env.DB.prepare(sql).bind(
        job.source, job.external_id, job.title, job.company || "", job.location || "", job.posted_at,
        job.url, job.description || "", job.experience_min, job.experience_max, job.scraped_at
      )));
    }
    await env.DB.prepare("UPDATE scrape_runs SET finished_at=?,status='complete',found=?,error=? WHERE id=?")
      .bind(new Date().toISOString(), jobs.length, warnings.join("; ").slice(0, 2000) || null, runId).run();
  } catch (error) {
    await env.DB.prepare("UPDATE scrape_runs SET finished_at=?,status='failed',error=? WHERE id=?")
      .bind(new Date().toISOString(), String(error?.message || error).slice(0, 2000), runId).run();
  }
  return true;
}

async function api(request, env, ctx, url) {
  const path = url.pathname, method = request.method;
  if (method === "GET" && path === "/api/me") return json({ user: await currentUser(request, env) });
  if (method === "GET" && path === "/api/status") return json({
    run: await env.DB.prepare("SELECT * FROM scrape_runs ORDER BY id DESC LIMIT 1").first(),
    integrations: { job_listings_api: Boolean(env.JLA_API_KEY?.trim()) }
  });
  if (method === "POST" && path === "/api/auth/register") {
    const data = await body(request), name = String(data.name || "").trim(), email = String(data.email || "").trim().toLowerCase(), password = String(data.password || "");
    if (name.length < 2 || !email.includes("@") || password.length < 8) return json({ error: "Use your name, a valid email, and at least 8 password characters." }, 400);
    try {
      const result = await env.DB.prepare("INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)")
        .bind(name, email, await passwordHash(password), new Date().toISOString()).run();
      return await authResponse(env, { id: result.meta.last_row_id, name, email }, 201);
    } catch (error) { return String(error).toLowerCase().includes("unique") ? json({ error: "An account with this email already exists." }, 409) : json({ error: "Could not create account." }, 500); }
  }
  if (method === "POST" && path === "/api/auth/login") {
    const data = await body(request), email = String(data.email || "").trim().toLowerCase();
    const row = await env.DB.prepare("SELECT * FROM users WHERE email=?").bind(email).first();
    if (!row || !await passwordMatches(String(data.password || ""), row.password_hash)) return json({ error: "Email or password is incorrect." }, 401);
    return await authResponse(env, { id: row.id, name: row.name, email: row.email });
  }
  if (method === "POST" && path === "/api/auth/logout") {
    const token = cookie(request, "session");
    if (token) await env.DB.prepare("DELETE FROM sessions WHERE token_hash=?").bind(await sha256(token)).run();
    return json({ ok: true }, 200, { "Set-Cookie": "session=; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=0" });
  }
  const user = await requireUser(request, env);
  if (user instanceof Response) return user;
  if (method === "GET" && path === "/api/jobs") {
    const query = buildJobsQuery(url.searchParams, user.id), result = await env.DB.prepare(query.sql).bind(...query.values).all();
    const sources = {};
    for (const job of result.results) sources[job.source] = (sources[job.source] || 0) + 1;
    return json({ jobs: result.results, count: result.results.length, sources });
  }
  if (method === "GET" && path === "/api/applications") return json(await applicationSummary(env, user.id));
  if (method === "POST" && path === "/api/applications") {
    const data = await body(request), status = String(data.status || ""), jobId = Number(data.job_id);
    if (!STATUSES.has(status) || !Number.isInteger(jobId)) return json({ error: status && !STATUSES.has(status) ? "Invalid application status." : "Invalid job." }, 400);
    const now = new Date().toISOString();
    try {
      await env.DB.prepare(`INSERT INTO applications(user_id,job_id,status,created_at,updated_at) VALUES(?,?,?,?,?)
        ON CONFLICT(user_id,job_id) DO UPDATE SET status=CASE WHEN applications.status='applied' AND excluded.status='opened'
        THEN applications.status ELSE excluded.status END,updated_at=excluded.updated_at`).bind(user.id, jobId, status, now, now).run();
    } catch { return json({ error: "Invalid job." }, 400); }
    return json(await applicationSummary(env, user.id));
  }
  if (method === "POST" && path === "/api/refresh") {
    const latest = await env.DB.prepare("SELECT id FROM scrape_runs WHERE status='running'").first();
    if (latest) return json({ started: false, message: "A refresh is already running." }, 409);
    ctx.waitUntil(runRefresh(env));
    return json({ started: true }, 202);
  }
  return json({ error: "Not found." }, 404);
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) return api(request, env, ctx, url);
    return env.ASSETS.fetch(request);
  },
  scheduled(_event, env, ctx) { ctx.waitUntil(runRefresh(env)); }
};
