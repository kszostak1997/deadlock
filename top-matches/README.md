# Deadlock Top Matches

A single-page web app for Deadlock with two views:

- **Top matches**: pick a hero and see their ten best ranked games, each compared with typical games of the same length, with the final build (exportable straight into the game) and the stat line.
- **Best heroes**: the three heroes with the highest average per game for healing, damage, kills, souls and more.

All data comes live from [deadlock-api.com](https://deadlock-api.com), and match pages open on [statlocker.gg](https://statlocker.gg). Not affiliated with Valve or Statlocker.

## Layout

`public/index.html` is the whole app: HTML, CSS and JavaScript in one file, with no build step and no server code.

## Run it locally

Open `public/index.html` in a browser.

## Deploy on Cloudflare

The site is deployed as a Cloudflare Worker with static assets, named **deadlock-builds**,
from the `top-matches/` folder of `kszostak1997/deadlock`. `wrangler.jsonc` in this folder
tells Wrangler to serve `public/`.

Worker build settings: production branch **`main`**, root directory **`top-matches`**, no build
command, deploy command **`npx wrangler deploy`**. Every push to `main` redeploys the site.
Optional: set the build watch paths to `top-matches/*`, so changes to the other apps don't
trigger a deploy.

To preview locally with Wrangler: `npx wrangler dev` from this folder.
