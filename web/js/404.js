import { requireUser } from "./api.js";
import { renderNav } from "./ui.js";

async function init() {
  const user = await requireUser();
  if (!user) return; // already redirecting to /login
  renderNav({ active: null, user });
}

init();

// Cosmetic only, safe to run regardless of auth state: the glow follows the
// pointer, and the heading occasionally "glitches" like signal interference.
document.addEventListener("mousemove", (e) => {
  const glow = document.querySelector(".coral-glow");
  if (!glow) return;
  const x = e.clientX / window.innerWidth;
  const y = e.clientY / window.innerHeight;
  glow.style.transform = `translate(${(x - 0.5) * 20}px, ${(y - 0.5) * 20}px)`;
});

setInterval(() => {
  const heading = document.querySelector("h2");
  if (heading && Math.random() > 0.95) {
    heading.classList.add("opacity-50");
    setTimeout(() => heading.classList.remove("opacity-50"), 150);
  }
}, 2000);
