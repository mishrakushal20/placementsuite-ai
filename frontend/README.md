# PlacementSuite AI - frontend

React 19 (Create React App). No UI framework: the design system is plain CSS in `src/index.css`.
Routing is a tiny hash router (`src/router.js`), so it deploys to any static host with no rewrite rules.

```
npm install
cp .env.example .env     # set REACT_APP_API_BASE_URL
npm start                # http://localhost:3000
npm run build            # production bundle in build/
```

Structure: `src/api.js` (fetch client), `src/auth.js` (auth context), `src/ui.js` (shared components),
`src/pages/*` (Landing, AuthPage, Dashboard, Setup, Interview, Report, Roadmap, Resume).
