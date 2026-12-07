import { header } from "./app.js";

header("");
document.getElementById("main").innerHTML = `
<h1>Deadlock coaching tools</h1>
<div class="tools">
 <a class="tool" href="/replay.html"><strong>ReplayCoach</strong>
  <p>Every match you play, analysed from the replay and scored against Night Shift pros:
  laning, farming, items, abilities, movement tech and fights.</p></a>
 <a class="tool" href="/trends.html"><strong>Trends and focus areas</strong>
  <p>The gaps to the pros that keep coming back across your last games.</p></a>
 <a class="tool" href="/aim.html"><strong>AimCoach</strong>
  <p>Flick accuracy, corrections, steadiness and sensitivity advice from your recorded mouse.</p></a>
 <a class="tool" href="https://deadlock-builds.kszostak1997.workers.dev/"><strong>Top Matches</strong>
  <p>Each hero's best ranked games and builds.</p></a>
</div>
<p class="muted" style="margin-top:24px">Replays are analysed on your PC by the agent
(<code>uv run deadlock-agent</code>). The site keeps working while it's off; new matches wait
until it's back.</p>`;
