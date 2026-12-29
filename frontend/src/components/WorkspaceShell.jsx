import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ROUTES } from '../routes';
import { smallScreen } from '../utils/smallScreen';
import '../dawn.css';

const WORKSPACES = [
  { route: ROUTES.AUDITOR, name: 'Contracts', about: 'Check it before you sign', icon: 'M6 3h9l4 4v14H6zM9.500 9h5M9.500 12.500h3M9 17.500c1.500-2.500 2.500-2.500 2.500 0 1-1.500 2-1.500 2.500 0h2' },
  { route: ROUTES.ANALYTICS, name: 'Spreadsheets', about: 'Get totals and trends', icon: 'M4.500 4.500h15a1.500 1.500 0 0 1 1.500 1.500v12a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 18V6a1.500 1.500 0 0 1 1.500-1.500zM3 9.500h18M3 14.500h18M9 4.500v15M15 4.500v15' },
  { route: ROUTES.LEARNING, name: 'Study', about: 'Remember your notes', icon: 'M4.500 9h11a1.500 1.500 0 0 1 1.500 1.500v8a1.500 1.500 0 0 1-1.500 1.500h-11A1.500 1.500 0 0 1 3 18.500v-8A1.500 1.500 0 0 1 4.500 9zM6 6h12.500A1.500 1.500 0 0 1 20 7.500V17M9 3h12.500' },
  { route: ROUTES.SIMULATOR, name: 'Interviews', about: 'Practise for a job', icon: 'M4.500 9a3.500 3.500 0 1 0 7 0a3.500 3.500 0 1 0-7 0M2 20.500c0-4 2.500-6 6-6s6 2 6 6M14.500 3.500H22v6h-3.500L16 12V9.500h-1.500z' },
  { route: ROUTES.CHAT, name: 'General chat', about: 'Ask any file a question', icon: 'M4 4.500h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1h-8.500L7 20.500v-4H4a1 1 0 0 1-1-1v-10a1 1 0 0 1 1-1zM7.500 9h9M7.500 12.500h5' },
];

const Icon = ({ path }) => <span className="icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d={path} /></svg></span>;

function WorkspaceMenu({ current, onNavigate }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);

  useEffect(() => {
    if (!open) return;
    const outside = (event) => { if (!box.current?.contains(event.target)) setOpen(false); };
    const escape = (event) => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      setOpen(false);
      box.current?.querySelector('button').focus();
    };
    const menu = box.current;
    document.addEventListener('pointerdown', outside);
    menu.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', outside);
      menu.removeEventListener('keydown', escape);
    };
  }, [open]);

  return (
    <div className="menu" ref={box}>
      <button type="button" aria-expanded={open} aria-label={`${current.name}, switch workspace`} onClick={() => setOpen(!open)}>
        <Icon path={current.icon} />{current.name}
      </button>
      {open && (
        <ul>
          {WORKSPACES.map(({ route, name, about, icon }) => (
            <li key={route.name}>
              <button type="button" aria-current={route === current.route ? 'page' : undefined}
                onClick={() => { setOpen(false); if (route !== current.route) onNavigate(route); }}>
                <Icon path={icon} /><span>{name}<small>{about}</small></span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Tabs({ tabs, tab, onTab }) {
  const nav = useRef(null);
  const line = useRef(null);
  useLayoutEffect(() => {
    const slide = () => {
      const open = nav.current?.querySelector('[aria-pressed=true]');
      if (open) line.current.style.transform = `translateX(${open.offsetLeft}px) scaleX(${open.offsetWidth / 100})`;
    };
    slide();
    if (typeof ResizeObserver === 'undefined') return;
    const watch = new ResizeObserver(slide);
    for (const element of [nav.current, ...nav.current.children]) watch.observe(element);
    return () => watch.disconnect();
  }, [tab]);
  return (
    <nav className="tabs" aria-label="Views" ref={nav}>
      {tabs.map(([id, name]) => <button key={id} type="button" aria-pressed={id === tab} onClick={() => onTab(id)}>{name}</button>)}
      <i ref={line} aria-hidden="true" />
    </nav>
  );
}

export default function WorkspaceShell({ workspace, list, tabs = [], tab, onTab, action, panel, onNavigateHome, onNavigate, onSignOut, children }) {
  const current = WORKSPACES.find(item => item.route.name === workspace);
  const [listState, setListState] = useState('auto');
  const covers = listState === 'open' && smallScreen();
  const showButton = useRef(null);
  const hideButton = useRef(null);
  const lastState = useRef(listState);

  useEffect(() => {
    if (lastState.current === listState) return;
    lastState.current = listState;
    (listState === 'open' ? hideButton : showButton).current?.focus();
  }, [listState]);

  return (
    <div className="dawn" data-workspace={workspace} data-list={listState}
      onKeyDown={(event) => { if (event.key === 'Escape' && covers) setListState('auto'); }}>
      <aside className="side" id="workspace-list" aria-label="Workspaces and chats">
        <div className="side-top">
          <button type="button" className="home" onClick={onNavigateHome} aria-label="Docent, back to the home page">Docent</button>
          <button type="button" className="hide" ref={hideButton} onClick={() => setListState(covers ? 'auto' : 'closed')} aria-label="Close the list" title="Close the list">
            <svg className="panel" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4.5" width="18" height="15" rx="2" /><path d="M9 4.500v15" /></svg>
            <svg className="cross" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>
        <WorkspaceMenu current={current} onNavigate={onNavigate} />
        {list(() => { if (covers) setListState('auto'); })}
        {onSignOut && <button type="button" className="out" onClick={onSignOut}>Sign out</button>}
      </aside>
      <div className="sheet" inert={covers}>
        <div className="bar">
          <button type="button" className="show" ref={showButton} onClick={() => setListState('open')} aria-expanded={listState === 'open'} aria-controls="workspace-list" aria-label={`${current.name}, open the list`}>
            <Icon path={current.icon} />{current.name}
          </button>
          {tabs.length > 0 && <Tabs tabs={tabs} tab={tab} onTab={onTab} />}
          {action}
        </div>
        {children}
      </div>
      {panel}
      {covers && <button type="button" className="shade" tabIndex={-1} aria-hidden="true" onClick={() => setListState('auto')} />}
    </div>
  );
}
