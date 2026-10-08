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

export async function getList(path, options = {}) {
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
    const raw = localStorage.getItem("xras_auth");
    if (raw) {
      const { token } = JSON.parse(raw);
      if (token) config.headers.Authorization = `Bearer ${token}`;
    }
  } catch {}
  return config;
});

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err?.response?.status === 401) {
      localStorage.removeItem("xras_auth");
      if (!window.location.pathname.startsWith("/giris")) window.location.href = "/giris";
    }
    return Promise.reject(err);
  }
);
