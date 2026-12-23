---
name: playwright
kind: mcp
secrets:
install: npx -y playwright@1.67.0-alpha-2026-12-17 install --with-deps chromium
access: a headless browser inside the bot's sandbox; the internet the sandbox can reach
---

# Connector: Playwright

A real, headless browser: open pages, click, fill forms, take screenshots, read what a page shows.

- Use it for: testing a web app the brief names, checking a page after a change, reading a page that needs JavaScript.
- Screenshots and traces go to `out/`.
- Never: log in with the human's accounts, buy, submit forms that send something outward, unless the brief says so and the human approved it.

```json
{"transport": "stdio", "command": "npx", "args": ["-y", "@playwright/mcp@0.0.88", "--headless", "--isolated"]}
```

The versions are pinned: `@playwright/mcp@0.0.88` depends on that dated Playwright pre-release (the package has no release on a stable Playwright), and the browser install must match it. Change both together.
