// Dev server only (npm start): forward backend calls to copilot-backend/server.py,
// so the app and the backend share one address. That way a single ngrok URL
// (or any other shared link) works for everyone, not just on this machine.
const { createProxyMiddleware } = require("http-proxy-middleware");

module.exports = function (app) {
  app.use(
    ["/get-token", "/copilot"],
    createProxyMiddleware({ target: "http://127.0.0.1:8080", changeOrigin: true })
  );
};
