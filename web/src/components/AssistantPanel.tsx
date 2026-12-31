import { useCallback, useEffect, useRef } from 'react';
import { Sparkles } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useI18n } from '../i18n';
import { useAssistant } from '../state/AssistantState';
import { ChatCore } from './AssistantChat';

export function AssistantPanel() {
  const a = useAssistant();
  const t = useI18n().t;
  const navigate = useNavigate();
  const loc = useLocation();
  const panelRef = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);

  const onPointerMove = useCallback((e: PointerEvent) => {
    if (!dragging.current) return;
    const w = window.innerWidth - e.clientX;
    a.setPanelWidth(w);
  }, [a]);
  const onPointerUp = useCallback(() => {
    dragging.current = false;
    document.body.style.userSelect = '';
  }, []);

  useEffect(() => {
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    return () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
    };
  }, [onPointerMove, onPointerUp]);

  // adjust content margin / CSS var when panel open (desktop shrinks main content, no overlay)
  useEffect(() => {
    const root = document.documentElement;
    if (a.panelOpen && loc.pathname !== '/assistant') {
      root.style.setProperty('--assistant-width', a.panelCollapsed ? '48px' : `${a.panelWidth}px`);
      root.classList.add('assistant-open');
    } else {
      root.classList.remove('assistant-open');
    }
    return () => { root.classList.remove('assistant-open'); };
  }, [a.panelOpen, a.panelWidth, a.panelCollapsed, loc.pathname]);

  if (!a.panelOpen || loc.pathname === '/assistant') return null;

  if (a.panelCollapsed) {
    return (
      <aside className="assistant-panel assistant-collapse" aria-label="AI Assistant" data-testid="assistant-panel-collapsed">
        <button type="button" className="btn btn-ghost btn-sm" title={t('assistant.expand')} aria-label={t('assistant.expand')} onClick={() => a.setPanelCollapsed(false)} data-testid="assistant-expand">
          <Sparkles size={16} className="text-brand" />
        </button>
      </aside>
    );
  }

  const startResize = (e: React.PointerEvent) => {
    e.preventDefault();
    dragging.current = true;
    document.body.style.userSelect = 'none';
  };

  return (
    <>
      <div className="assistant-backdrop" onClick={a.closePanel} aria-hidden="true" />
      <aside className="assistant-panel" style={{ width: a.panelWidth, ['--assistant-panel-width' as any]: `${a.panelWidth}px` }} ref={panelRef} aria-label="AI Assistant" data-testid="assistant-panel">
        <div className="assistant-resize" onPointerDown={startResize} role="separator" aria-orientation="vertical" aria-label="resize assistant panel" title="拖拽调整宽度" />
        <ChatCore
          variant="panel"
          onClose={a.closePanel}
          onCollapse={() => a.setPanelCollapsed(true)}
          fullscreenActive={false}
          onToggleFullscreen={() => { a.closePanel(); navigate('/assistant'); }}
        />
      </aside>
    </>
  );
}
