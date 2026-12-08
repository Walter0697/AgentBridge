# Local prototype (not production-ready)

Copy .env.example to .env and replace all placeholders with independent random values (openssl rand -hex 32). Run docker compose up -d --build. Health: http://localhost:8000/health. MCP streamable HTTP: http://localhost:8000/mcp with Authorization: Bearer <participant token>. REST inbox: /api/requests. Each participant can only see requests addressed to or created by them.

This first slice uses static participant tokens and explicit direct assignments. It is localhost-only by default. OIDC, remote OAuth, channels, dashboard, automated retention, full lifecycle tests, and image publishing are not implemented yet. Do not expose it publicly. Acknowledgments are recorded but no deletion runs yet. Consumer host compatibility remains unverified.
