function showSection() {
  const links = [...document.querySelectorAll('[data-section]')];
  const active = links.find((link) => link.hash === location.hash) || links[0];
  for (const link of links) {
    document.getElementById(link.dataset.section).hidden = link !== active;
    if (link === active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
}

showSection();
window.addEventListener('hashchange', showSection);

document.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-open], button[data-close]');
  if (!button) return;
  if (button.hasAttribute('data-close')) {
    button.closest('dialog').close();
    return;
  }
  document.getElementById(button.dataset.open).showModal();
});

// The static forms have no submission endpoints yet.
document.addEventListener('submit', (event) => event.preventDefault());
