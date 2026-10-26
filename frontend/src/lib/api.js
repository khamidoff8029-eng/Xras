import axios from "axios";

const configured = (process.env.REACT_APP_BACKEND_URL || "").trim().replace(/\/+$/, "");
if (process.env.NODE_ENV === "production") {
  let url;
  try { url = new URL(configured); } catch { throw new Error("Production backend URL is invalid"); }
  if (url.protocol !== "https:" || url.username || url.password || url.search || url.hash || url.pathname !== "/") {
    throw new Error("Production backend URL must be an HTTPS origin");
  }
}
export const BACKEND_URL = configured;
export const API = `${BACKEND_URL}/api`;

export const api = axios.create({ baseURL: API });

const listRequests = new Map();
let customerList = null;
const CUSTOMER_CACHE_MS = 30000;

function sessionKey() {
  try {
    const session = JSON.parse(sessionStorage.getItem("xras_auth") || "null");
    return session ? JSON.stringify([session.token, session.user?.id, session.user?.role, session.user?.customer_id]) : "";
  } catch { return ""; }
}

export function clearListCache() {
  customerList = null;
  listRequests.clear();
}

// Share only default list reads. Custom headers, filters and cancellation remain independent.
export async function getList(path, options = {}) {
  if (Object.keys(options).length) return fetchList(path, options);
  const session = sessionKey();
  const key = JSON.stringify([session, path]);
  if (path === "/customers" && customerList?.session === session && customerList.expires > Date.now()) {
    return { ...customerList.response, data: JSON.parse(JSON.stringify(customerList.response.data)) };
  }
  let pending = listRequests.get(key);
  if (!pending) {
    pending = fetchList(path, options).then(response => {
      if (sessionKey() !== session) throw new Error("Oturum değişti; liste yeniden yüklenmeli.");
      if (path === "/customers" && listRequests.get(key) === pending) {
        customerList = { session, response, expires: Date.now() + CUSTOMER_CACHE_MS };
      }
      return response;
    }).finally(() => {
      if (listRequests.get(key) === pending) listRequests.delete(key);
    });
    listRequests.set(key, pending);
  }
  const response = await pending;
  return { ...response, data: JSON.parse(JSON.stringify(response.data)) };
}

async function fetchList(path, options = {}) {
  const data = [];
  let offset = 0;
  for (let page = 0; page < 100; page += 1) {
    const response = await api.get(path, { ...options, params: { ...options.params, limit: 500, offset } });
    if (!Array.isArray(response.data)) throw new Error("Liste yanıtı geçersiz.");
    data.push(...response.data);
    const hasMore = response.headers?.["x-has-more"];
    // Legacy API arrays have no paging headers; preserve that contract.
    if (hasMore == null || hasMore === "false") return { ...response, data };
    const next = Number(response.headers["x-next-offset"]);
    if (!response.data.length || !Number.isInteger(next) || next <= offset) throw new Error("Liste sayfalaması ilerleyemedi.");
    offset = next;
  }
  throw new Error("Liste çok büyük; müşteri filtresiyle daraltın. Eksik liste gösterilmedi.");
}

api.interceptors.request.use((config) => {
  try {
    const raw = sessionStorage.getItem("xras_auth");
    if (raw) {
      const { token } = JSON.parse(raw);
      if (token) config.headers.Authorization = `Bearer ${token}`;
    }
  } catch {}
  return config;
});

api.interceptors.response.use(
  (res) => {
    // Customer rows include branch/device counts and manager details.
    const telemetryRead = res.config?.method?.toLowerCase() === "post" && res.config.url === "/operations/device-telemetry";
    if (res.config?.method && !telemetryRead && !["get", "head", "options"].includes(res.config.method.toLowerCase())) clearListCache();
    return res;
  },
  (err) => {
    if (err?.response?.status === 401) {
      clearListCache();
      sessionStorage.removeItem("xras_auth");
      if (!window.location.pathname.startsWith("/giris")) window.location.href = "/giris";
    }
    return Promise.reject(err);
  }
);
