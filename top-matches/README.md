# Deadlock Top Matches

A single-page web app for Deadlock with two views:

- **Top matches**: pick a hero and see their ten best ranked games, each compared with typical games of the same length, with the final build (exportable straight into the game) and the stat line.
- **Best heroes**: the three heroes with the highest average per game for healing, damage, kills, souls and more.

All data comes live from [deadlock-api.com](https://deadlock-api.com), and match pages open on [statlocker.gg](https://statlocker.gg). Not affiliated with Valve or Statlocker.

## Layout

`public/index.html` is the whole app: HTML, CSS and JavaScript in one file, with no build step and no server code.

## Run it locally

Open `public/index.html` in a browser.

## Deploy on Cloudflare Pages

This site now lives in the `top-matches/` folder of the `kszostak1997/deadlock` repo.

1. In the Cloudflare dashboard, open **Workers & Pages**, create a **Pages** project and connect it to Git. Pick `kszostak1997/deadlock`.
2. Production branch: **`main`**. Framework preset: **None**. Build command: leave it empty.
3. Under **Root directory (advanced)**, set **`top-matches`**. Build output directory: **`public`**.
4. Optional: under **Build watch paths**, include only `top-matches/*`, so changes to the other apps don't redeploy this site.
5. Save and deploy. Every push to `main` that touches `top-matches/` redeploys the site.
