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

1. In the Cloudflare dashboard, open **Workers & Pages**, create a **Pages** project and choose to connect it to Git. Pick this repository.
2. Framework preset: **None**. Build command: leave it empty. Build output directory: **`public`**.
3. Save and deploy. Every push to `main` redeploys the site automatically.
