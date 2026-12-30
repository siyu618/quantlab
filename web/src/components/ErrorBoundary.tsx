import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props { children: ReactNode }
interface State { error: Error | null }

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };
  static getDerivedStateFromError(error: Error): State { return { error }; }
  componentDidCatch(error: Error, info: ErrorInfo) { console.error('UI error', error, info); }
  render() {
    if (this.state.error) {
      return (
        <div className="p-6">
          <div className="panel p-5 max-w-xl">
            <div className="text-[14px] font-semibold mb-1">页面渲染出错 / Render error</div>
            <div className="text-[12px] text-muted break-words">{this.state.error.message}</div>
            <button type="button" className="btn mt-3" onClick={() => { this.setState({ error: null }); window.location.reload(); }}>重新加载 / Reload</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
