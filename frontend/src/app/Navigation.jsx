import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { homeFor } from './home';
import { useAuth } from '../context/AuthContext.jsx';
import { getUnreadCount } from '../features/notifications/notificationsApi.js';

const paths = {
  dashboard: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  calendar: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2Z M7 3v4m10-4v4M3 10h18 M7 14h2m3 0h2m-7 3h2',
  book: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
  exams: 'M8 5H5v16h14V5h-3 M9 3h6v4H9z M8 14l3 3 5-6',
  skills: 'M3 20h18M5 16v-3m6 3V9m6 7V5',
  registration: 'M14 3H5v18h14V8z M14 3v6h5 M9 12h3m-3 4h6',
  docs: 'M3 7V5q0-1 2-1h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2Z M3 10h18',
  licence: 'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2Z M10 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0M5 16q3-5 6 0m3-6h5m-5 4h3',
  bell: 'M5 10a7 7 0 1 1 14 0c0 4 2 5 2 7H3c0-2 2-3 2-7m5 10q2 3 4 0',
  user: 'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M4 21v-2q0-5 8-5t8 5v2',
  users: 'M12 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M2 20v-1q0-4 6-4t6 4v1M16 5q6 3 0 6m1 4q5 1 5 5',
  history: 'M3 10a9 9 0 1 1 2 8M3 4v6h6m3-3v5l4 2',
  settings: 'M4 6h16M4 12h16M4 18h16M8 4v4m8 2v4m-5 2v4',
  lock: 'M5 11h14v10H5z M8 11V7a4 4 0 1 1 8 0v4m-4 4v2',
  logout: 'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5',
  next: 'm9 6 6 6-6 6',
  menu: 'M3 6h18M3 12h18M3 18h18',
  close: 'M6 6l12 12M6 18 18 6',
  mail: 'M3 5h18v14H3z M3 6l9 7 9-7',
  card: 'M3 6h18v12H3z M3 10h18 M7 15h4',
};

export function Icon({ name, size = 20 }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]} />
  </svg>;
}

export function Avatar({ name }) {
  const words = name.trim().split(/\s+/);
  return <span className="avatar" aria-hidden="true">{(words[0][0] + (words.length > 1 ? words.at(-1)[0] : '')).toUpperCase()}</span>;
}

function Brand({ to }) {
  return <Link className="wordmark" to={to}>
    <svg width="36" height="34" viewBox="0 0 36 34" aria-hidden="true">
      <path fill="#245bea" d="M10 3h26l-5 7H7zm-4 10h22l-5 7H11L7 31H0z"/>
      <path fill="#71afff" d="M14 23h7l-6 8h-4z"/>
    </svg>FirstGear
  </Link>;
}

// Each destination is shared by the sidebar and the account shortcuts.
export function shortcuts(role) {
  if (role === 'parent') return [['users', '/family', 'My family', 'View linked learners']];
  if (role === 'student') return [
    ['calendar', '/operations?page=recovery', 'Lesson changes', 'Review proposed timetable changes'],
    ['registration', '/enrolment', 'Training registration', 'Manage your profile and enrolment'],
    ['book', '/choose-course', 'Choose a course', 'Compare packages for your vehicle category'],
    ['card', '/operations?page=checkout', 'Pay fees', 'Pay an invoice or instalment online'],
    ['docs', '/documents', 'Your documents', 'Upload files and check verification'],
    ['licence', '/licensing', 'Licence applications', 'Track applications and test dates'],
  ];
  if (role === 'instructor') return [
    ['calendar', '/instructor/timetable', 'Timetable', 'View your upcoming lessons'],
    ['skills', '/progress-report', 'Progress reports', 'Review individual student progress'],
  ];
  const links = [['users', '/students', 'Student records', 'Review enrolments, documents and licences']];
  if (role === 'admin') links.push(
    ['settings', '/school-setup', 'Set up your school', 'Review your first-time setup'],
    ['user', '/accounts', 'Manage accounts', 'Create accounts and manage access'],
  );
  if (['admin', 'manager'].includes(role)) links.push(['history', '/audit', 'Audit history', 'Review activity across the school']);
  return links;
}

function Sidebar({ user, close }) {
  const [unread, setUnread] = useState(0);
  const { pathname } = useLocation();
  useEffect(() => {
    let active = true;
    const refresh = () => getUnreadCount().then(data => {
      if (active) setUnread(data.unread_count);
    }).catch(() => { if (active) setUnread(0); });
    refresh();
    const timer = setInterval(() => { if (!document.hidden) refresh(); }, 60000);
    window.addEventListener('notifications-read', refresh);
    return () => {
      clearInterval(timer);
      active = false;
      window.removeEventListener('notifications-read', refresh);
    };
  }, [pathname]);
  const student = user.role === 'student';
  const parent = user.role === 'parent';
  const office = ['manager','admin','technical_staff'].includes(user.role);
  const workspace = [['dashboard', homeFor(user.role), parent ? 'My family' : student ? 'My progress' : 'Overview']];
  if (!parent) workspace.push(['calendar', '/operations?page=scheduling', 'Schedule'],
    ['book', student ? '/learning' : '/learning/manage', 'Learning centre'],
    ['exams', '/learning/exams', student ? 'Exams' : 'Exam studio'], ['skills', '/assessments', 'Skills'],
    ['mail', '/calls', 'Callbacks']);
  if (student || office) workspace.push(['users','/family',student?'Family & consent':'Admissions']);
  if (user.role==='instructor') workspace.push(['docs','/garage','Report incident']);
  if (office) workspace.push(['calendar','/rto','RTO calendar'], ['docs','/garage','Fleet desk']);
  if (['manager','admin'].includes(user.role)) workspace.push(['skills','/finance','Payroll & tax']);
  const groups = [
    ['Workspace', workspace],
    ...(parent ? [] : [[student ? 'My training' : office ? 'Administration' : 'Teaching', shortcuts(user.role)]]),
    ['Preferences', [['bell','/notifications','Notifications'],['settings', '/settings', 'Settings']]],
  ];
  const active = (path, isActive) => isActive && (!path.includes('?') || path.endsWith(location.search || '?page=dashboard')) ? 'active' : '';
  return <div className="sidebar">
    <div className="brand-row">
      <Brand to={workspace[0][1]} />
      {close && <button aria-label="Close navigation" onClick={close}><Icon name="close" /></button>}
    </div>
    <nav aria-label="Main navigation">
      {groups.map(([title, links]) => <div key={title}>
        <p>{title}</p>
        {links.map(([icon, path, label]) =>
          <NavLink key={path} to={path} className={({isActive}) => active(path,isActive)} end={path !== '/students' && path !== '/settings'} onClick={close}>
            <Icon name={icon} />{label}
            {icon === 'bell' && unread > 0 && <span className="notice-count">{unread}</span>}
          </NavLink>)}
      </div>)}
    </nav>
    <NavLink to="/account" className="sidebar-user" aria-label="My account" onClick={close}>
      <Avatar name={user.fullName} />
      <span><strong>{user.fullName}</strong><small>{user.role === 'admin' ? 'Owner' : user.role.replaceAll('_', ' ')}</small></span>
      <Icon name="next" size={16} />
    </NavLink>
  </div>;
}

export function Layout() {
  const { user } = useAuth();
  const { pathname, state } = useLocation();
  const drawer = useRef(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    setOpen(false);
    window.scrollTo(0, 0);
  }, [pathname]);

  if (!user) return <div className="public-shell">
    <header><Brand to="/" />
      {pathname !== '/sign-in' && <Link to="/sign-in">Sign in</Link>}
    </header>
    <main><Outlet /></main>
  </div>;

  const home = homeFor(user.role);
  return <div className="portal">
    <aside className="desktop-nav"><Sidebar user={user} /></aside>
    <header className="mobile-bar">
      <button aria-label="Open navigation" onClick={() => { setOpen(true); drawer.current.showModal(); }}>
        <Icon name="menu" size={24} />
      </button>
      <Brand to={home} />
      <Link to="/account" aria-label="My account"><Avatar name={user.fullName} /></Link>
    </header>
    <dialog ref={drawer} aria-label="Navigation" onClose={() => setOpen(false)}
      onClick={event => { if (event.target === drawer.current) drawer.current.close(); }}>
      {open && <Sidebar user={user} close={() => drawer.current.close()} />}
    </dialog>
    <main className="content">
      {user.role === 'admin' && state?.fromSchoolSetup &&
        <Link className="mb-3 inline-flex min-h-11 items-center font-semibold text-blue-700 underline" to="/school-setup">
          Back to school setup
        </Link>}
      <Outlet />
    </main>
    <nav className="mobile-footer" aria-label="Quick navigation">
      {[
        ['dashboard', home, 'Home'],
        user.role === 'parent' ? ['user','/account','Account'] : ['calendar', '/operations?page=scheduling', 'Schedule'],
        ['bell', '/notifications', 'Inbox'],
        ['settings', '/settings', 'Settings'],
      ].map(([icon, path, label]) => <NavLink to={path} key={path} className={({isActive}) => isActive && (!path.includes('?') || path.endsWith(location.search || '?page=dashboard')) ? 'active' : ''}>
        <Icon name={icon} size={21} />{label}
      </NavLink>)}
    </nav>
  </div>;
}
