// Page register: hash path → page. App.svelte shows the matching page, More.svelte lists the entries with `more`.
// A new page is one entry here.
//   path:  '/a/b' or with parameters '/printer/:id'; the entry matching the most leading parts wins, '/' is the fallback
//   props: (params, query) → props of the component
//   key:   (params, query) → the page is rebuilt when this changes
//   role:  'admin' → admins only (others go one level up)
//   requester: true → wish accounts (family mode) may open it too; they get no other page (allow list)
//   more:  { group, order, icon, tint, label } → row on the More page (groups: moreGroups below)
import Printers from './Printers.svelte';
import Print from './Print.svelte';
import PrinterDetail from './PrinterDetail.svelte';
import Search from './Search.svelte';
import Library from './Library.svelte';
import More from './More.svelte';
import Account from './more/Account.svelte';
import Notifications from './more/Notifications.svelte';
import Tokens from './more/Tokens.svelte';
import Accounts from './more/Accounts.svelte';
import Spools from './more/Spools.svelte';
import Stats from './more/Stats.svelte';
import Profiles from './more/Profiles.svelte';
import ProfileEdit from './more/ProfileEdit.svelte';
import Calibrate from './more/Calibrate.svelte';
import Appearance from './more/Appearance.svelte';
import Users from './more/Users.svelte';
import Instance from './more/Instance.svelte';
import About from './more/About.svelte';
import Onboarding from '../components/onboarding/Onboarding.svelte';
import Gallery from './Gallery.svelte';
import Wishes from './Wishes.svelte';
import Queue from './Queue.svelte';

/** Groups on the More page, in this order (header: locale key, none = without header). */
export const moreGroups = [
  { id: 'you', header: 'more.section_you' },
  { id: 'workshop', header: 'more.section_workshop' },
  { id: 'admin', header: 'more.section_admin' },
  { id: 'end' },
];

export const routes = [
  { path: '/', component: Printers, more: { group: 'workshop', order: 10, icon: 'printer', tint: '#30b0c7', label: 'more.printers' } },
  { path: '/print', component: Print, requester: true },
  { path: '/printer/:id', component: PrinterDetail, props: (p) => ({ printerId: Number(p.id) }), key: (p) => p.id },
  { path: '/search', component: Search, key: (p, q) => `${q.q}|${q.order}`, requester: true },
  { path: '/library', component: Library, requester: true },
  { path: '/wishes', component: Wishes, requester: true },
  { path: '/queue', component: Queue, key: (p, q) => q.start || '', more: { group: 'workshop', order: 15, icon: 'layers', tint: '#5856d6', label: 'more.queue' } },
  { path: '/more', component: More, requester: true },
  { path: '/setup', component: Onboarding, role: 'admin', more: { group: 'admin', order: 5, icon: 'sparkles', tint: '#ff2d55', label: 'more.onboarding' } },
  { path: '/more/account', component: Account, requester: true },
  { path: '/more/appearance', component: Appearance, requester: true, more: { group: 'you', order: 10, icon: 'paintbrush', tint: '#5856d6', label: 'more.appearance' } },
  { path: '/more/notifications', component: Notifications, requester: true, more: { group: 'you', order: 20, icon: 'bell', tint: '#ff3b30', label: 'more.notifications' } },
  { path: '/more/tokens', component: Tokens, more: { group: 'you', order: 30, icon: 'key', tint: '#ff9500', label: 'more.tokens' } },
  { path: '/more/accounts', component: Accounts, requester: true, more: { group: 'you', order: 40, icon: 'link', tint: '#00ae42', label: 'more.accounts' } },
  { path: '/more/spools', component: Spools, more: { group: 'workshop', order: 20, icon: 'spool', tint: '#ff9500', label: 'more.spools' } },
  { path: '/more/stats', component: Stats, more: { group: 'workshop', order: 30, icon: 'gauge', tint: '#af52de', label: 'more.stats' } },
  { path: '/more/timelapses', component: Gallery, key: (p, q) => q.job || '', more: { group: 'workshop', order: 35, icon: 'camera', tint: '#ff2d55', label: 'more.timelapses' } },
  { path: '/more/profiles', component: Profiles, more: { group: 'workshop', order: 40, icon: 'sliders', tint: '#34c759', label: 'more.profiles' } },
  { path: '/more/calibrate', component: Calibrate, key: (p, q) => `${q.printer || ''}|${q.tool || ''}`, more: { group: 'workshop', order: 45, icon: 'scale', tint: '#5ac8fa', label: 'more.calibrate' } },
  { path: '/more/calibrate/:id', component: Calibrate, props: (p) => ({ calibId: Number(p.id) }), key: (p) => p.id },
  { path: '/more/profiles/:id', component: ProfileEdit, props: (p) => ({ profileId: Number(p.id) }), key: (p) => p.id },
  { path: '/more/users', component: Users, role: 'admin', more: { group: 'admin', order: 10, icon: 'people', tint: '#007aff', label: 'more.users' } },
  { path: '/more/instance', component: Instance, role: 'admin', more: { group: 'admin', order: 20, icon: 'gear', tint: '#8e8e93', label: 'more.instance' } },
  { path: '/more/about', component: About, requester: true, more: { group: 'end', order: 10, icon: 'info', tint: '#8e8e93', label: 'more.about' } },
];
