// Matching for the page register (pages/routes.js), kept free of Svelte so it can be tested with node.

/** Split '/printer/:id' into ['printer', ':id']. */
export function segments(path) {
  return path.split('/').filter(Boolean);
}

/**
 * The page for the hash path parts: the entry whose path matches the most leading parts wins,
 * longer paths are ignored (like '/more/account/x' → account). '/' matches everything, so it is the fallback.
 * Returns { route, params } or null.
 */
export function matchRoute(routes, parts) {
  let best = null;
  for (const r of routes) {
    const segs = segments(r.path);
    if (segs.length > parts.length || (best && segs.length <= best.len)) continue;
    const params = {};
    const ok = segs.every((s, i) => (s.startsWith(':') ? ((params[s.slice(1)] = parts[i]), true) : s === parts[i]));
    if (ok) best = { route: r, params, len: segs.length };
  }
  return best && { route: best.route, params: best.params };
}

/**
 * Whether the signed-in user may open the page (role: 'admin' → admins only).
 * Wish accounts (family mode, user.is_requester) only get pages marked `requester: true`.
 */
export function allowed(r, user) {
  if (user?.is_requester) return !!r.requester;
  return !r.role || (r.role === 'admin' && !!user?.is_admin);
}

/** Where to send someone who may not open the page: wish accounts to their wishes, others one level up. */
export function fallbackPath(r, user) {
  return user?.is_requester ? '/wishes' : parentPath(r);
}

/** Where to send someone who may not open the page: one level up ('/more/users' → '/more'). */
export function parentPath(r) {
  const segs = segments(r.path);
  return '/' + segs.slice(0, -1).join('/');
}

/** Entries for the More page, per group, sorted by more.order. */
export function moreEntries(routes, group, user) {
  return routes
    .filter((r) => r.more?.group === group && allowed(r, user))
    .sort((a, b) => (a.more.order ?? 0) - (b.more.order ?? 0));
}
