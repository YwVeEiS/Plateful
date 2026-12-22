// Page register: hash path → page. App.svelte shows the matching page, More.svelte lists the entries with `more`.
// A new page is one entry here.
//   path:  '/a/b' or with parameters '/printer/:id'; the entry matching the most leading parts wins, '/' is the fallback
//   props: (params, query) → props of the component
//   key:   (params, query) → the page is rebuilt when this changes
//   role:  'admin' → admins only (others go one level up)
//   requester: true → wish accounts (family mode) may open it too; they get no other page (allow list)
//   more:  { group, order, icon, tint, label } → row on the More page (groups: moreGroups below)
// Each page is its own chunk, loaded on first use (lib/lazy.svelte.js); this file only holds loaders and metadata,
// so More.svelte can read it without pulling in every page.
import { lazy } from '../lib/lazy.svelte.js';

// the printer list is the start page: App.svelte loads it right after sign-in
export const Printers = lazy(() => import('./Printers.svelte'));
const Print = lazy(() => import('./Print.svelte'));
const PrinterDetail = lazy(() => import('./PrinterDetail.svelte'));
const Search = lazy(() => import('./Search.svelte'));
const Library = lazy(() => import('./Library.svelte'));
const More = lazy(() => import('./More.svelte'));
const Account = lazy(() => import('./more/Account.svelte'));
const Notifications = lazy(() => import('./more/Notifications.svelte'));
const Tokens = lazy(() => import('./more/Tokens.svelte'));
const Accounts = lazy(() => import('./more/Accounts.svelte'));
const Spools = lazy(() => import('./more/Spools.svelte'));
const Stats = lazy(() => import('./more/Stats.svelte'));
const Profiles = lazy(() => import('./more/Profiles.svelte'));
const ProfileEdit = lazy(() => import('./more/ProfileEdit.svelte'));
const Calibrate = lazy(() => import('./more/Calibrate.svelte'));
const Appearance = lazy(() => import('./more/Appearance.svelte'));
const Hints = lazy(() => import('./more/Hints.svelte'));
const Users = lazy(() => import('./more/Users.svelte'));
const Instance = lazy(() => import('./more/Instance.svelte'));
const About = lazy(() => import('./more/About.svelte'));
const Onboarding = lazy(() => import('../components/onboarding/Onboarding.svelte'));
const Gallery = lazy(() => import('./Gallery.svelte'));
const Wishes = lazy(() => import('./Wishes.svelte'));
const Queue = lazy(() => import('./Queue.svelte'));

/** Groups on the More page, in this order (header: locale key, none = without header). */
export const moreGroups = [
  { id: 'print', header: 'more.section_print' },
  { id: 'material', header: 'more.section_material' },
  { id: 'learn', header: 'more.section_learn' },
  { id: 'settings', header: 'more.section_settings' },
  { id: 'connections', header: 'more.section_connections' },
  { id: 'admin', header: 'more.section_admin' },
  { id: 'end' },
];

export const routes = [
  {
    path: '/',
    component: Printers,
    more: { group: 'print', order: 10, icon: 'printer', tint: '#30b0c7', label: 'more.printers' },
  },
  { path: '/print', component: Print, requester: true },
  { path: '/printer/:id', component: PrinterDetail, props: (p) => ({ printerId: Number(p.id) }), key: (p) => p.id },
  { path: '/search', component: Search, key: (p, q) => `${q.q}|${q.order}`, requester: true },
  { path: '/library', component: Library, requester: true },
  { path: '/wishes', component: Wishes, requester: true },
  {
    path: '/queue',
    component: Queue,
    key: (p, q) => q.start || '',
    more: { group: 'print', order: 20, icon: 'layers', tint: '#5856d6', label: 'more.queue' },
  },
  { path: '/more', component: More, requester: true },
  {
    path: '/setup',
    component: Onboarding,
    role: 'admin',
    more: { group: 'admin', order: 30, icon: 'sparkles', tint: '#ff2d55', label: 'more.onboarding' },
  },
  { path: '/more/account', component: Account, requester: true },
  {
    path: '/more/appearance',
    component: Appearance,
    requester: true,
    more: { group: 'settings', order: 10, icon: 'paintbrush', tint: '#5856d6', label: 'more.appearance' },
  },
  {
    path: '/more/hints',
    component: Hints,
    requester: true,
    more: { group: 'settings', order: 20, icon: 'eye', tint: '#0a84ff', label: 'more.hints' },
  },
  {
    path: '/more/notifications',
    component: Notifications,
    requester: true,
    more: { group: 'settings', order: 30, icon: 'bell', tint: '#ff3b30', label: 'more.notifications' },
  },
  {
    path: '/more/tokens',
    component: Tokens,
    more: { group: 'connections', order: 20, icon: 'key', tint: '#ff9500', label: 'more.tokens' },
  },
  {
    path: '/more/accounts',
    component: Accounts,
    requester: true,
    more: { group: 'connections', order: 10, icon: 'link', tint: '#00ae42', label: 'more.accounts' },
  },
  {
    path: '/more/spools',
    component: Spools,
    more: { group: 'material', order: 10, icon: 'spool', tint: '#ff9500', label: 'more.spools' },
  },
  {
    path: '/more/materials',
    component: lazy(() => import('./more/Materials.svelte')),
    props: (p, q) => ({ focus: q.m || '' }),
    key: (p, q) => q.m || '',
    more: { group: 'material', order: 20, icon: 'bulb', tint: '#ffcc00', label: 'more.materials' },
  },
  {
    path: '/more/stats',
    component: Stats,
    more: { group: 'print', order: 40, icon: 'gauge', tint: '#af52de', label: 'more.stats' },
  },
  {
    path: '/more/timelapses',
    component: Gallery,
    key: (p, q) => q.job || '',
    more: { group: 'print', order: 50, icon: 'camera', tint: '#ff2d55', label: 'more.timelapses' },
  },
  {
    path: '/more/profiles',
    component: Profiles,
    more: { group: 'print', order: 30, icon: 'sliders', tint: '#34c759', label: 'more.profiles' },
  },
  {
    path: '/more/calibrate',
    component: Calibrate,
    key: (p, q) => `${q.printer || ''}|${q.tool || ''}`,
    more: { group: 'learn', order: 20, icon: 'scale', tint: '#5ac8fa', label: 'more.calibrate' },
  },
  {
    path: '/more/learn',
    component: lazy(() => import('./more/Learn.svelte')),
    more: { group: 'learn', order: 10, icon: 'sparkles', tint: '#ff2d55', label: 'more.learn' },
  },
  { path: '/more/calibrate/:id', component: Calibrate, props: (p) => ({ calibId: Number(p.id) }), key: (p) => p.id },
  { path: '/more/profiles/:id', component: ProfileEdit, props: (p) => ({ profileId: Number(p.id) }), key: (p) => p.id },
  {
    path: '/more/users',
    component: Users,
    role: 'admin',
    more: { group: 'admin', order: 10, icon: 'people', tint: '#007aff', label: 'more.users' },
  },
  {
    path: '/more/instance',
    component: Instance,
    role: 'admin',
    more: { group: 'admin', order: 20, icon: 'gear', tint: '#8e8e93', label: 'more.instance' },
  },
  {
    path: '/more/about',
    component: About,
    requester: true,
    more: { group: 'end', order: 10, icon: 'info', tint: '#8e8e93', label: 'more.about' },
  },
];

// signed-out pages, outside the register (App.svelte picks them)
export const Login = lazy(() => import('./Login.svelte'));
export const Setup = lazy(() => import('./Setup.svelte'));
export const Join = lazy(() => import('./Join.svelte'));
export const Reset = lazy(() => import('./Reset.svelte'));
