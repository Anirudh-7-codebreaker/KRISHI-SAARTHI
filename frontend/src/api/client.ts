const API_BASE_URL = import.meta.env.VITE_API_URL;

async function getResponseErrorMessage(response: Response): Promise<string> {
  const body = await response.text();
  if (!body.trim()) {
    return `Request failed with status ${response.status}.`;
  }

  try {
    const payload: unknown = JSON.parse(body);
    if (payload && typeof payload === "object" && "detail" in payload) {
      const detail = (payload as { detail: unknown }).detail;
      if (typeof detail === "string") {
        return detail;
      }
      if (Array.isArray(detail)) {
        const messages = detail
          .map((item) => {
            if (!item || typeof item !== "object" || !("msg" in item)) return "";
            return String((item as { msg: unknown }).msg).replace(/^Value error,\s*/i, "");
          })
          .filter(Boolean);
        if (messages.length > 0) {
          return messages.join(". ");
        }
      }
    }
  } catch {
    return body;
  }

  return body;
}

export async function apiFetch<T>(
  endpoint: string,
  options?: RequestInit
): Promise<T> {

  const authState =
    localStorage.getItem("auth-state") ??
    sessionStorage.getItem("auth-session-state");

  let token: string | null = null;

  if (authState) {
    token = JSON.parse(authState).token;
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,

    headers: {
      "Content-Type": "application/json",

      ...(token
        ? {
          Authorization: `Bearer ${token}`,
        }
        : {}),

      ...options?.headers,
    },
  });

  if (!response.ok) {
    throw new Error(await getResponseErrorMessage(response));
  }

  return response.json();
}