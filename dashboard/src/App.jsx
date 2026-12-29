import { useEffect, useState } from "react";
import { MAIN_SPACE, getSpace, getToken, prefs, setSpace, setToken, signInExpired } from "./core/api.js";
import Brain from "./core/Brain.jsx";
import { ThemeToggle, Wordmark } from "./core/Brand.jsx";
import { cachedGet, flushOutbox, onOutbox, pending } from "./core/cache.js";
import Icon from "./core/Icon.jsx";
import Jobs from "./core/Jobs.jsx";
import Memory from "./core/Memory.jsx";
import Notifications from "./core/Notifications.jsx";
import Plugins from "./core/Plugins.jsx";
import OfflineBar from "./core/OfflineBar.jsx";
import Settings from "./core/Settings.jsx";
import Setup from "./core/Setup.jsx";
import SpacePicker from "./core/SpacePicker.jsx";
import StatusButton, { StatusList } from "./core/Status.jsx";
import Feedback from "./core/Feedback.jsx";
import useKeyboard from "./core/useKeyboard.js";
import useMedia from "./core/useMedia.js";
import useScrollAway from "./core/useScrollAway.js";
import useSheet from "./core/useSheet.js";
import { PLUGINS } from "./plugins/index.js";

const CORE_TABS = [
  { id: "memory", label: "Memory", Panel: Memory, group: "Brain" },
  { id: "schedule", label: "Schedule", Panel: Jobs, group: "Brain" },
  { id: "plugins", label: "Plugins", Panel: Plugins },
  { id: "settings", label: "Settings", Panel: Settings },
];
// On a phone the brain gets its own tab instead of a column.
const BRAIN_TAB = { id: "brain", label: "Brain", Panel: null };
// How many tabs fit in the phone's bottom bar before the rest go under "More".
const BAR_SLOTS = 4;
const BRAIN_KEY = "kms.brainOpen";
const BAR_KEY = "kms.phoneBar"; // the phone bottom bar's tabs, by id
const OVERLAY_BELOW = 1100; // px; matches the narrow-desktop media query in styles.css
// The sidebar's sections, in this order. A plugin picks one with `group` in its index.js.
const GROUPS = ["Daily", "Money", "Sources", "Brain"];

export default function App() {
  const [health, setHealth] = useState(null);
  const [plugins, setPlugins] = useState([]);
  const [tab, setTabState] = useState(() => new URLSearchParams(window.location.search).get("tab"));
  const [token, setTok] = useState(getToken());
  const [refused, setRefused] = useState(false); // the backend said the API token is missing or wrong
  const [more, setMore] = useState(false);
  const [choosing, setChoosing] = useState(false); // More sheet: picking the bottom bar's tabs
  const [captureOpen, setCaptureOpen] = useState(false); // phone: the capture box in a sheet
  // The setup guide: opens by itself on a new install, or with ?setup=1 / Settings > Open the setup guide.
  // Holds the step to start at ("plugin:notion"), or true for "wherever you left off".
  const [setupOpen, setSetupOpen] = useState(() => {
    const v = new URLSearchParams(window.location.search).get("setup");
    return v == null ? false : (v.startsWith("plugin:") ? v : true);
  });
  useEffect(() => {
    const open = (e) => setSetupOpen(e.detail || true);
    window.addEventListener("kms:setup", open);
    return () => window.removeEventListener("kms:setup", open);
  }, []);
  const phone = useMedia("(max-width: 760px)");
  useKeyboard(phone);
  const scrolledAway = useScrollAway(tab); // phone: the capture button steps aside while you read down
  // Desktop: the brain is a panel beside the content that you can close. Remembered in this browser.
  // Under 1100px the brain floats over the page, so it starts closed there whatever was saved.
  const [barPick, setBarPickState] = useState(() => { try { return JSON.parse(localStorage.getItem(BAR_KEY) || "[]"); } catch { return []; } });
  const setBarPick = (ids) => { setBarPickState(ids); try { localStorage.setItem(BAR_KEY, JSON.stringify(ids)); } catch { /* ignore */ } };
  const [brainOpen, setBrainOpenState] = useState(() => {
    if (window.innerWidth < OVERLAY_BELOW) return false;
    try { return localStorage.getItem(BRAIN_KEY) !== "false"; } catch { return true; }
  });
  useEffect(() => {
    if (!brainOpen) return undefined;
    const esc = (e) => { if (e.key === "Escape" && window.innerWidth < OVERLAY_BELOW) setBrainOpenState(false); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [brainOpen]);
  const setBrainOpen = (v) => {
    setBrainOpenState(v);
    // Only the wide layout's choice is remembered; opening the overlay on a small window doesn't change it.
    if (window.innerWidth >= OVERLAY_BELOW) try { localStorage.setItem(BRAIN_KEY, String(v)); } catch { /* ignore */ }
  };
  // Bumped whenever something is added, so panels refresh their lists.
  const [version, setVersion] = useState(0);
  const changed = () => setVersion((v) => v + 1);

  // Spaces (Personal, Work...): each has its own sources, memory and chats. The choice is kept in
  // this browser and sent with every request; switching reloads every panel and the brain.
  const [space, setSpaceState] = useState(getSpace);
  const [spaces, setSpaces] = useState([]);
  function chooseSpace(id) {
    setSpace(id);
    setSpaceState(id);
    changed();
  }
  useEffect(() => {
    cachedGet("/api/spaces").then((r) => {
      setSpaces(r.data.spaces || []);
      if (!(r.data.spaces || []).some((s) => s.id === getSpace())) chooseSpace(MAIN_SPACE);
    }).catch(() => setSpaces([]));
  }, [token]);
  const brainProps = { onChange: changed, spaces, space, onSpace: chooseSpace };

  // Offline: the last /health and plugin list are kept in this browser, so the tabs still show.
  const [offline, setOffline] = useState(null); // null, or { savedAt } while the backend can't be reached
  const [waiting, setWaiting] = useState(() => pending().length);
  const [checked, setChecked] = useState(0);

  useEffect(() => {
    cachedGet("/health").then(async (h) => {
      Object.assign(prefs, h.data.prefs || {}); setHealth(h.data);
      setOffline(h.offline ? { savedAt: h.savedAt, signIn: await signInExpired() } : null);
    }).catch(async () => { setHealth(null); setOffline({ signIn: await signInExpired() }); });
    cachedGet("/api/plugins").then((p) => { setPlugins(p.data); setRefused(false); })
      .catch((err) => { setPlugins([]); setRefused(err.status === 401); });
  }, [version, token, checked]);

  // Send changes made while offline: now, when the browser says it's back online, and every 30 s while some wait.
  useEffect(() => onOutbox((list) => setWaiting(list.length)), []);
  useEffect(() => {
    const retry = () => flushOutbox().then((sent) => { if (sent) changed(); setChecked((c) => c + 1); });
    if (pending().length) retry();
    window.addEventListener("online", retry);
    const t = waiting ? setInterval(retry, 30000) : null;
    return () => { window.removeEventListener("online", retry); if (t) clearInterval(t); };
  }, [waiting]);
  const retryNow = () => flushOutbox().then((sent) => { if (sent) changed(); setChecked((c) => c + 1); });
  const offlineBar = <OfflineBar offline={!!offline} signIn={!!offline?.signIn} savedAt={offline?.savedAt} waiting={waiting} onRetry={retryNow} />;

  // Keep the tab in the address, so a reload (or the home-screen app reopening) lands on the same tab.
  function setTab(id) {
    setTabState(id);
    setMore(false);
    setCaptureOpen(false);
    const url = new URL(window.location.href);
    url.searchParams.set("tab", id);
    window.history.replaceState(window.history.state, "", url);
    window.scrollTo(0, 0);
  }

  // Tabs: each enabled backend plugin that has a dashboard panel, then the core tabs.
  const enabled = new Set(plugins.map((p) => p.id));
  const pluginTabs = PLUGINS.filter((p) => enabled.has(p.id));
  // On a phone the bottom bar holds three tabs you pick (More > Choose bar tabs; the first three by
  // default) and the brain; the rest go under More.
  const allTabs = [...pluginTabs, ...CORE_TABS];
  const picked = barPick.map((id) => allTabs.find((t) => t.id === id)).filter(Boolean).slice(0, BAR_SLOTS - 1);
  const inBarTabs = picked.length ? picked : pluginTabs.slice(0, BAR_SLOTS - 1);
  const tabs = phone ? [...inBarTabs, BRAIN_TAB, ...allTabs.filter((t) => !inBarTabs.includes(t))] : allTabs;
  const current = tabs.find((t) => t.id === tab) || tabs[0];
  const Panel = current.Panel;
  const onBrain = current.id === "brain";
  // A source that isn't connected yet shows how to connect it instead of a panel that can only fail.
  // A plugin whose tab still works in part sets whenUnset: "banner".
  const info = plugins.find((p) => p.id === current.id);
  const unset = !!info && !offline && info.status !== "ready" && info.status !== "error";
  const panel = Panel && <Panel key={space} version={version} onChange={changed} onOpen={setTab} />;
  const panelBody = !unset ? panel : current.whenUnset === "banner"
    ? <><NotConnected plugin={info} tab={current} onOpen={setTab} compact />{panel}</>
    : <NotConnected plugin={info} tab={current} onOpen={setTab} />;
  const isUnset = (t) => { const p = plugins.find((x) => x.id === t.id); return !!p && p.status !== "ready" && p.status !== "error"; };

  // Signed out: the backend wants API_TOKEN and this browser has none, or the wrong one.
  const needsToken = !!health?.auth_required && (!token || refused);
  const tokenBox = health?.auth_required && (
    <label className="token-field">
      {needsToken && <span className="warn-text small-text">{token ? "That API token was refused. Check API_TOKEN in .env." : "Enter your API token (API_TOKEN in .env) to see your data."}</span>}
      <input className="token" type="password" placeholder="API token" value={token} autoFocus={needsToken}
        onChange={(e) => { setTok(e.target.value); setToken(e.target.value); }} />
    </label>
  );
  if (health && !offline && (setupOpen || health.setup?.show)) {
    const close = () => {
      setSetupOpen(false);
      setHealth((h) => ({ ...h, setup: { ...h.setup, show: false } }));
      const url = new URL(window.location.href);
      url.searchParams.delete("setup");
      window.history.replaceState(window.history.state, "", url);
      changed();
    };
    return <Setup health={health} start={typeof setupOpen === "string" ? setupOpen : null} onClose={close} onSignedIn={(t) => { setTok(t); setRefused(false); changed(); }} />;
  }

  // Example questions for the empty brain chat, from the enabled plugins.
  const examples = [...pluginTabs.flatMap((p) => p.examples || []).slice(0, 5), "Remember that I prefer deep work before noon"];
  const bars = PLUGINS.filter((p) => p.Bar && enabled.has(p.id)).map((p) => <p.Bar key={p.id} onChange={changed} />);

  if (phone) {
    const inBar = tabs.slice(0, BAR_SLOTS);
    const rest = tabs.slice(BAR_SLOTS);
    const issues = health ? plugins.filter((p) => p.status !== "ready") : [];
    // One round "C" (capture) button on every tab but the brain. It's a letter, not a +, so it never
    // looks like a tab's own add button. The page gets room at the bottom to scroll clear of it.
    const showFab = !onBrain && bars.length > 0;
    return (
      <div className={`app phone ${onBrain ? "on-brain" : ""}`} data-space={spaces.length > 1 ? space : undefined}>
        <header className="topbar">
          <div className="brand"><Wordmark size={24} /><h2 className="topbar-tab">{current.label}</h2></div>
          {!onBrain && <SpacePicker spaces={spaces} space={space} onChange={chooseSpace} className="topbar-space" />}
          <div className="topbar-actions">
            <ThemeToggle />
            {health && !offline && needsToken && (
              <button type="button" className="ghost attention" onClick={() => setMore(true)}>Sign in</button>
            )}
            <Notifications version={version} onOpen={setTab} />
          </div>
        </header>

        {offlineBar}

        <main className={`phone-main${showFab ? " has-fab" : ""}`}>
          {onBrain ? <section className="brain-col"><Brain key={space} {...brainProps} examples={examples} /></section>
            : <section><div className="panel" key={current.id}>{panelBody}</div></section>}
        </main>

        <nav className="bottom-nav" aria-label="Sections">
          {inBar.map((t) => (
            <button key={t.id} className={current.id === t.id && !more ? "active" : ""} onClick={() => setTab(t.id)}>
              <Icon name={t.id} path={t.icon} /><span>{t.label}</span>
            </button>
          ))}
          <button className={more || rest.some((t) => t.id === current.id) ? "active" : ""} onClick={() => setMore(!more)}
            aria-label={issues.length ? `More, ${issues.length} to set up` : "More"}>
            <span className="nav-icon"><Icon name="more" />{issues.length > 0 && <span className="nav-dot" aria-hidden="true" />}</span><span>More</span>
          </button>
        </nav>

        {showFab && (
          <button type="button" className={`capture-fab${scrolledAway ? " away" : ""}`} onClick={() => setCaptureOpen(true)} aria-label="Capture something" title="Capture">
            <span className="capture-fab-letter" aria-hidden="true">C</span>
          </button>
        )}
        {captureOpen && (
          <MoreSheet label="Capture" onClose={() => setCaptureOpen(false)}>
            <div className="sheet-capture">{bars}</div>
          </MoreSheet>
        )}

        {more && (
          <MoreSheet onClose={() => { setMore(false); setChoosing(false); }}>
            {!choosing ? (
              <div className="sheet-tabs">
                {rest.map((t) => (
                  <button key={t.id} className={current.id === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
                    <Icon name={t.id} path={t.icon} /><span>{t.label}</span>
                  </button>
                ))}
              </div>
            ) : (
              <>
                <p className="muted small-text sheet-hint">Tap three tabs for the bottom bar. The brain always has its own place.</p>
                <div className="sheet-tabs choosing">
                  {allTabs.map((t) => {
                    const on = inBarTabs.includes(t);
                    return (
                      <button key={t.id} className={on ? "picked" : ""} aria-pressed={on} onClick={() => {
                        const ids = inBarTabs.map((x) => x.id);
                        // Picking a fourth drops the oldest pick, so the bar always has three.
                        setBarPick(on ? ids.filter((id) => id !== t.id) : [...ids, t.id].slice(-(BAR_SLOTS - 1)));
                      }}>
                        <Icon name={t.id} path={t.icon} /><span>{t.label}</span>
                        {on && <span className="pick-mark" aria-hidden="true">✓</span>}
                      </button>
                    );
                  })}
                </div>
              </>
            )}
            <div className="sheet-actions">
              <button type="button" className="ghost small" onClick={() => setChoosing(!choosing)}>{choosing ? "Done" : "Choose bar tabs"}</button>
              {choosing && picked.length > 0 && <button type="button" className="link small-text" onClick={() => setBarPick([])}>Back to the usual tabs</button>}
            </div>
            <h3>Status{issues.length > 0 && <span className="warn-text"> · {issues.length} to set up</span>}</h3>
            <StatusList health={health} plugins={plugins} />
            {tokenBox && <div className="sheet-token">{tokenBox}</div>}
            <Feedback health={health} plugins={plugins} />
            <p className="muted small-text build">{buildLabel()}</p>
          </MoreSheet>
        )}
      </div>
    );
  }

  const navItem = (t) => (
    <button key={t.id} className={`side-item ${current.id === t.id ? "active" : ""} ${isUnset(t) ? "unset" : ""}`} onClick={() => setTab(t.id)}
      title={isUnset(t) ? `${t.label}: not connected yet` : t.label} aria-current={current.id === t.id ? "page" : undefined}>
      <span className="side-icon"><Icon name={t.id} path={t.icon} size={20} /></span><span className="side-label">{t.label}</span>
      {isUnset(t) && <span className="side-badge">Set up</span>}
    </button>
  );
  // Sidebar sections: each tab names its group (Daily, Money, Sources, Brain); tabs without one go last.
  const grouped = [...pluginTabs, ...CORE_TABS.filter((t) => t.group)];
  const names = [...GROUPS, ...new Set(grouped.map((t) => t.group).filter((g) => g && !GROUPS.includes(g)))];
  const sections = [...names.map((g) => [g, grouped.filter((t) => t.group === g)]), ["", grouped.filter((t) => !t.group)]]
    .filter(([, list]) => list.length);

  return (
    <div className={`app desk ${brainOpen ? "brain-open" : ""}`} data-space={spaces.length > 1 ? space : undefined}>
      <aside className="sidebar">
        <div className="side-brand"><Wordmark /><Notifications version={version} onOpen={setTab} /></div>
        <SpacePicker spaces={spaces} space={space} onChange={chooseSpace} className="side-space" />
        <nav className="side-nav" aria-label="Sections">
          {sections.map(([g, list]) => (
            <div key={g || "other"} className="side-group" role="group" aria-label={g || "Other"}>
              {g && <div className="side-heading">{g}</div>}
              {list.map(navItem)}
            </div>
          ))}
          <hr className="side-sep" />
          {CORE_TABS.filter((t) => !t.group).map(navItem)}
        </nav>
        <div className="side-foot">
          <StatusButton health={health} plugins={plugins} offline={!!offline} needsToken={needsToken} footer={buildLabel()}
            extra={tokenBox && <div className="sheet-token">{tokenBox}</div>}
            links={<Feedback health={health} plugins={plugins} />} />
        </div>
      </aside>

      <div className="workspace">
        <div className="topline">
          <div className="topline-bars">{bars}</div>
          {!brainOpen && (
            <button type="button" className="ghost brain-toggle" onClick={() => setBrainOpen(true)} title="Open the brain: ask or tell Noggin anything">
              <Icon name="brain" size={18} /><span>Ask Noggin</span>
            </button>
          )}
          <SpacePicker spaces={spaces} space={space} onChange={chooseSpace} className="topline-space" />
          <ThemeToggle className="topline-theme" />
        </div>
        {offlineBar}
        <main className="work">
          <section className="main-panel"><div className="panel" key={current.id}>{panelBody}</div></section>
          {brainOpen && (
            // Under 1100px the brain floats over the page; tapping beside it closes it (CSS shows this only then).
            <button type="button" className="brain-backdrop" aria-label="Close the brain" tabIndex={-1} onClick={() => setBrainOpen(false)} />
          )}
          {brainOpen && (
            <section className="brain-col"><Brain key={space} {...brainProps} examples={examples} onClose={() => setBrainOpen(false)} /></section>
          )}
        </main>
      </div>
    </div>
  );
}

// Which version of the dashboard this browser has loaded. Useful after an update on a phone.
function buildLabel() {
  const t = typeof __BUILD_TIME__ === "string" ? new Date(__BUILD_TIME__) : null;
  const v = typeof __KMS_VERSION__ === "string" ? `Noggin ${__KMS_VERSION__}` : "";
  const built = t ? `built ${t.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}` : "";
  return [v, built].filter(Boolean).join(", ");
}

// The phone's "More" sheet: swipe it down, tap outside or press Back to close it.
function MoreSheet({ onClose, children, label = "More" }) {
  const { sheetProps } = useSheet(onClose);
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={label} onClick={(e) => e.stopPropagation()} {...sheetProps}>
        <div className="sheet-grip" />
        {children}
      </div>
    </div>
  );
}

// Shown in place of a source's tab until it is connected: what it is and one button to connect it.
function NotConnected({ plugin, tab, onOpen, compact }) {
  const name = plugin.name || tab.label;
  const signIn = plugin.status === "needs_signin";
  const open = () => window.dispatchEvent(new CustomEvent("kms:setup", { detail: `plugin:${plugin.id}` }));
  if (compact) {
    return (
      <div className="not-connected compact">
        <span><b>{name}</b> isn't connected yet. {signIn ? "Sign in to see it here." : "Connect it to see it here."}</span>
        <button type="button" className="small" onClick={open}>{signIn ? "Sign in" : `Connect ${name}`}</button>
      </div>
    );
  }
  return (
    <div className="not-connected">
      <span className="not-connected-icon"><Icon name={tab.id} path={tab.icon} size={28} /></span>
      <h2>{signIn ? `Sign in to ${name}` : `Connect ${name}`}</h2>
      {plugin.description && <p>{plugin.description}</p>}
      <p className="muted">The setup guide walks you through it, a step at a time. It takes a few minutes.</p>
      <div className="row">
        <button type="button" onClick={open}>{signIn ? "Sign in" : `Connect ${name}`}</button>
        <button type="button" className="ghost" onClick={() => onOpen("plugins")}>Don't use {name}? Turn it off</button>
      </div>
      {plugin.detail && <details className="muted small-text"><summary>If you edit .env yourself</summary>{plugin.detail}</details>}
    </div>
  );
}
