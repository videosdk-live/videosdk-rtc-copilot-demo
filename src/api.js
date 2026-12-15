const API_BASE_URL = "https://api.videosdk.live";
// The backend makes the VideoSDK token from the API key and secret, so the
// secret never reaches the browser. By default it is reached through the same
// address as the app (see src/setupProxy.js).
const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
// A backend serving several orgs picks this org's keys from X-Org-Id.
const ORG_ID = process.env.REACT_APP_ORG_ID || "";
const BACKEND_HEADERS = {
  ...(ORG_ID && { "X-Org-Id": ORG_ID }),
  // Lets requests through ngrok's free-tier browser warning page.
  ...(BACKEND_URL.includes("ngrok") && { "ngrok-skip-browser-warning": "true" }),
};

export const getToken = async () => {
  try {
    const res = await fetch(`${BACKEND_URL}/get-token`, { headers: BACKEND_HEADERS });
    const { token } = await res.json();
    return token;
  } catch (err) {
    console.error("Could not get a token from the backend", err);
    return null;
  }
};

export const createMeeting = async ({ token }) => {
  const url = `${API_BASE_URL}/v2/rooms`;
  const options = {
    method: "POST",
    headers: { Authorization: token, "Content-Type": "application/json" },
  };

  const response = await fetch(url, options)
  const data = await response.json()

  if (data.roomId) {
    return { meetingId: data.roomId, err: null }
  } else {
    return { meetingId: null, err: data.error }
  }

};

export const validateMeeting = async ({ roomId, token }) => {
  const url = `${API_BASE_URL}/v2/rooms/validate/${roomId}`;

  const options = {
    method: "GET",
    headers: { Authorization: token, "Content-Type": "application/json" },
  };

  const response = await fetch(url, options)

  if (response.status === 400) {
    const data = await response.text()
    return { meetingId: null, err: data }
  }

  const data = await response.json()

  if (data.roomId) {
    return { meetingId: data.roomId, err: null }
  } else {
    return { meetingId: null, err: data.error }
  }

};

export const startCopilot = async ({ meetingId }) => {
  try {
    const res = await fetch(`${BACKEND_URL}/copilot/start`, {
      method: "POST",
      headers: { ...BACKEND_HEADERS, "Content-Type": "application/json" },
      body: JSON.stringify({ meetingId }),
    });
    return { ok: res.ok, ...(await res.json()) };
  } catch (err) {
    console.error("Copilot: could not start the bot", err);
    return { ok: false };
  }
};
