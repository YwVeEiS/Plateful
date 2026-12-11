// Queue across printers (feature 8): orders wait for the next free printer that fits. Loaded once,
// after that the live channel ("order" events) keeps them current.
import { get } from './api.js';
import { onLive } from './live.svelte.js';
import { session } from './session.svelte.js';

export const orderStore = $state({ loaded: false, error: null, orders: [] });

export { OPEN, sortedOrders, orderCounts, wantsFrom } from './queue.js';

let started = false;

export async function loadOrders() {
  if (!session.user || session.user.is_requester) return;
  try {
    orderStore.orders = (await get('/orders')).orders;
    orderStore.error = null;
  } catch (e) {
    orderStore.error = e;
  } finally {
    orderStore.loaded = true;
  }
}

export function upsertOrder(o) {
  if (!o?.id) return;
  const i = orderStore.orders.findIndex((x) => x.id === o.id);
  if (i >= 0) orderStore.orders[i] = o;
  else orderStore.orders.push(o);
}

export function startOrders() {
  if (started) return;
  started = true;
  onLive((msg) => {
    if (msg.type === 'hello' && orderStore.loaded) loadOrders();
    else if (msg.type === 'order') upsertOrder(msg.order);
  });
  loadOrders();
}
