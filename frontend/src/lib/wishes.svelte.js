// Family mode: print wishes of wish accounts (role requester). Summary for the navigation badge,
// live updates and linking a wish to the job the admin creates on the print page.
import { get, post } from './api.js';
import { onLive } from './live.svelte.js';
import { session } from './session.svelte.js';

export const wishStore = $state({ open: 0, requesters: 0, total: 0, version: 0 });

export async function loadWishSummary() {
  if (!session.user) return;
  try {
    Object.assign(wishStore, await get('/wishes/summary'));
  } catch {
    /* egal */
  }
}

onLive((msg) => {
  if (msg.type === 'hello') loadWishSummary();
  if (msg.type === 'wish') {
    wishStore.version += 1; // pages reload their list
    loadWishSummary();
  }
});

/** Whether the admin navigation shows "Wishes": as soon as there is a wish account or a wish. */
export function showWishesNav(user) {
  return !!user?.is_requester || (!!user?.is_admin && (wishStore.requesters > 0 || wishStore.total > 0));
}

/** After printing on the print page (#/print/<file>?wish=<id>): the wish follows that job from now on. */
export async function linkWish(wishId, jobId) {
  if (!wishId || !jobId) return;
  try {
    await post(`/wishes/${wishId}/approve`, { job_id: jobId });
  } catch {
    /* the job runs anyway; the admin can link it again on the wishes page */
  }
}

export const ACTIVE = ['open', 'approved', 'queued', 'printing'];

/** Colour dots: '#RRGGBB' → readable name is not needed, the dot shows it. */
export function sameColor(a, b) {
  return a.color.toUpperCase() === b.color.toUpperCase() && (a.material || '') === (b.material || '');
}
