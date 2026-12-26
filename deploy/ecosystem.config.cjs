// PM2 process file — alternative to systemd/Docker:  pm2 start deploy/ecosystem.config.cjs && pm2 save
const path = require("path");
const backend = path.resolve(__dirname, "..", "backend");
const python = process.env.CAREERBUNKER_PYTHON || "python3";

module.exports = {
  apps: [
    {
      name: "careerbunker-api",
      cwd: backend,
      script: python,
      args: "-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers",
      interpreter: "none",
      env: { AUTO_MIGRATE: "true" },
      autorestart: true,
      max_restarts: 50,
      restart_delay: 3000,
    },
    {
      name: "careerbunker-worker",
      cwd: backend,
      script: python,
      args: "-m app.cli run-all",
      interpreter: "none",
      autorestart: true,
      kill_timeout: 30000,
      restart_delay: 5000,
    },
  ],
};
