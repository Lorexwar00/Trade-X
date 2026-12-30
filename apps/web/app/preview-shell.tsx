'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { destinations, navigation, overview, settings, type Destination } from './navigation';

export default function PreviewShell() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [expandedGroup, setExpandedGroup] = useState<string | null | undefined>(undefined);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pathname = usePathname();
  const router = useRouter();
  const previousPath = useRef(pathname);
  const active = destinations.find((destination) => destination.previewPath === pathname) ?? overview;
  const activeGroup = navigation.find((group) => group.destinations.some((destination) => destination.id === active.id));
  const openGroup = sidebarCollapsed ? null : (expandedGroup === undefined ? activeGroup?.id ?? null : expandedGroup);
  const isOverview = active.id === overview.id;

  useEffect(() => {
    if (previousPath.current === pathname) return;
    previousPath.current = pathname;
    const group = navigation.find((item) => item.destinations.some((entry) => entry.previewPath === pathname));
    setExpandedGroup(group?.id ?? null);
    setMenuOpen(false);
    requestAnimationFrame(() => headingRef.current?.focus());
  }, [pathname]);

  useEffect(() => {
    const mobile = window.matchMedia('(max-width: 620px)');
    const expandOnMobile = () => { if (mobile.matches) setSidebarCollapsed(false); };
    expandOnMobile();
    mobile.addEventListener('change', expandOnMobile);
    return () => mobile.removeEventListener('change', expandOnMobile);
  }, []);

  function navigateTo(destination: Destination) {
    const group = navigation.find((item) => item.destinations.some((entry) => entry.id === destination.id));
    setExpandedGroup(group?.id ?? null);
    setMenuOpen(false);
    router.push(destination.previewPath);
  }

  function renderDestination(destination: Destination) {
    return (
      <Link
        className="nav-destination"
        href={destination.previewPath}
        key={destination.id}
        aria-current={active.id === destination.id ? 'page' : undefined}
        onClick={() => setMenuOpen(false)}
      >
        {destination.label}
      </Link>
    );
  }

  return (
    <div className="shell">
      <a className="skip-link" href="#main-content">Salta al contenuto</a>
      <aside className={`sidebar${sidebarCollapsed ? ' is-collapsed' : ''}`}>
        <div className="brand">
          <span className="logo">X</span>
          <div>TRADE<span>-X</span><small>TRADER WORKSPACE</small></div>
        </div>
        <button className="sidebar-collapse" type="button" aria-pressed={sidebarCollapsed} aria-label="Barra laterale compatta" title={sidebarCollapsed ? 'Espandi barra laterale' : 'Comprimi barra laterale'} onClick={() => setSidebarCollapsed(value => !value)}><span aria-hidden="true">{sidebarCollapsed ? '»' : '«'}</span></button>
        <p className="side-label">IL TUO SPAZIO</p>
        <button
          className="menu-toggle"
          type="button"
          aria-controls="primary-navigation"
          aria-expanded={menuOpen}
          aria-label={menuOpen ? 'Chiudi il menu principale' : 'Apri il menu principale'}
          onClick={() => setMenuOpen((open) => !open)}
        >
          <span aria-hidden="true">☰</span>{menuOpen ? 'Chiudi menu' : 'Apri menu'}
        </button>
        <nav id="primary-navigation" className={menuOpen ? 'is-open' : ''} aria-label="Navigazione principale">
          {navigation.map((group) => {
            const expanded = openGroup === group.id;
            const selected = group.destinations.some((destination) => destination.id === active.id);
            const isSingle = group.destinations.length === 1;
            return (
              <section className="nav-group" key={group.id}>
                <button
                  className={`nav-group-button${selected ? ' active' : ''}`}
                  type="button"
                  aria-label={group.label}
                  title={group.label}
                  aria-expanded={isSingle ? undefined : expanded}
                  aria-controls={isSingle ? undefined : `nav-${group.id}`}
                  aria-current={isSingle && selected ? 'page' : undefined}
                  onClick={() => { if (isSingle) { navigateTo(group.destinations[0]); return; } if (sidebarCollapsed) { setSidebarCollapsed(false); setExpandedGroup(group.id); return; } setExpandedGroup(expanded ? null : group.id); }}
                >
                  <span className="nav-icon" aria-hidden="true">{group.icon}</span><span className="nav-label">{group.label}</span>
                  {!isSingle && <span className="nav-chevron" aria-hidden="true">{expanded ? '⌄' : '›'}</span>}
                </button>
                {!isSingle && (
                  <div className="nav-submenu" id={`nav-${group.id}`} hidden={!expanded}>
                    {group.destinations.map(renderDestination)}
                  </div>
                )}
              </section>
            );
          })}
          <div className="nav-divider" />
          <p className="nav-section-label">IMPOSTAZIONI</p>
          <div className="nav-submenu settings-menu">{settings.map(renderDestination)}</div>
        </nav>
        <div className="side-bottom"><span className="dot" /> Anteprima pubblica<small>V1 · dati non collegati</small></div>
      </aside>

      <main id="main-content" tabIndex={-1}>
        <header>
          <div className="crumb">TRADE-X <span>/</span> {active.label.toUpperCase()}</div>
          <span className="preview">ANTEPRIMA SENZA ACCOUNT</span>
        </header>
        <div className="content">
          <div className="heading">
            <div>
              <div className="eyebrow">● &nbsp; IL TUO TRADING, CON PIÙ CONTESTO</div>
              <h1 ref={headingRef} tabIndex={-1}>{isOverview ? 'Il tuo spazio di trading.' : active.label}</h1>
              <p>{active.description}</p>
            </div>
            <div className="mode">● &nbsp; SOLO ANALISI</div>
          </div>

          {isOverview ? (
            <>
              <div className="cards">
                {['CONTI', 'OPERAZIONI', 'MISURE DI RISCHIO', 'NOTE JOURNAL'].map((label) => (
                  <div className="metric" key={label}><span>{label}</span><strong>—</strong><small>Nessun dato registrato</small></div>
                ))}
              </div>
              <div className="grid">
                <section className="panel hero" aria-labelledby="overview-title">
                  <div className="panel-top"><span>PANORAMICA</span><span className="tag">ANTEPRIMA</span></div>
                  <div className="hero-symbol" aria-hidden="true">⌁</div>
                  <h2 id="overview-title">Inizia dal tuo metodo.</h2>
                  <p>Trade-X organizzerà contesto, operazioni e risultati in uno spazio personale di analisi. Questa anteprima pubblica non carica, conserva o mostra dati finanziari.</p>
                  <div className="actions">
                    <button className="primary" type="button" onClick={() => navigateTo(settings[0])}>Apri il profilo →</button>
                    <button className="secondary" type="button" onClick={() => navigateTo(navigation.find((group) => group.id === 'trading')!.destinations[0])}>Apri i conti</button>
                    <Link className="secondary" href="/strategy-lab">Apri Strategy Lab →</Link>
                    <Link className="secondary" href="/login">Accedi →</Link>
                  </div>
                </section>
                <section className="panel" aria-labelledby="steps-title">
                  <div className="panel-top"><span>PRIMI PASSI</span><span>01 / 03</span></div>
                  <h2 id="steps-title">Esplora gli spazi</h2>
                  {[settings[0], navigation.find((group) => group.id === 'trading')!.destinations[0], navigation.find((group) => group.id === 'trading')!.destinations[3]].map((destination, index) => (
                    <button className="step" type="button" key={destination.id} onClick={() => navigateTo(destination)}>
                      <b>0{index + 1}</b><span><strong>{destination.label}</strong><small>{destination.description}</small></span><em aria-hidden="true">↗</em>
                    </button>
                  ))}
                </section>
              </div>
              <div className="notice"><span aria-hidden="true">◎</span><div><strong>Solo analisi, senza ordini.</strong><p>Questa anteprima non ha feed, account, dati finanziari o operazioni eseguibili.</p></div></div>
            </>
          ) : (
            <section className="panel empty" aria-labelledby="empty-title">
              <div className="empty-icon" aria-hidden="true">◇</div>
              <span className="status-badge">{active.status ?? 'Anteprima senza dati'}</span>
              <h2 id="empty-title">{active.status === 'In attesa dei dati' ? 'Nessun dato disponibile' : 'Sezione in preparazione'}</h2>
              <p>{active.description}</p>
              {active.id === 'strategy.list' && <Link className="secondary" href="/strategy-lab">Apri l’area riservata Strategy Lab →</Link>}
              <button className="secondary" type="button" onClick={() => navigateTo(overview)}>Torna alla panoramica</button>
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
