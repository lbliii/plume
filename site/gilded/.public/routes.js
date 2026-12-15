window.plumeRoutes = Object.freeze({"home": "/", "publishing": "/product/publishing", "agents": "/product/agents", "editions": "/product/editions", "studio": "/product/studio", "onboarding": "/use-cases/onboarding", "api": "/use-cases/api", "support": "/use-cases/support", "migration": "/use-cases/migration", "enterprise": "/enterprise", "start": "/start", "installation": "/docs/installation", "quickstart": "/docs/quickstart", "check": "/docs/check", "design": "/design"});
(() => {
  const redirect = () => {
    const [key, ...rest] = location.hash.slice(1).split('/');
    if (location.pathname !== '/' || !Object.hasOwn(plumeRoutes, key)) return;
    const dest = plumeRoutes[key] + location.search + (rest.length ? '#' + rest.join('/') : '');
    location.replace(dest);
  };
  redirect();
  addEventListener('hashchange', redirect);
})();
