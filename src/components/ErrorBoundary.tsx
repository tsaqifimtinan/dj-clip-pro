import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RotateCw, RefreshCw } from 'lucide-react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    error: null,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('[CheatClip ErrorBoundary caught an unhandled error]:', error, errorInfo);
  }

  public handleReset = () => {
    this.setState({ hasError: false, error: null });
  };

  public handleReload = () => {
    window.location.reload();
  };

  public render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            minHeight: '75vh',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '2.5rem 1.5rem',
            color: 'var(--ink)',
            fontFamily: "var(--font-sans)",
            textAlign: 'center',
            boxSizing: 'border-box',
          }}
        >
          <div
            style={{
              background: 'var(--page)',
              border: '1.5px solid var(--error)',
              padding: '2.5rem 2rem',
              maxWidth: '680px',
              width: '100%',
              position: 'relative',
            }}
          >
            <div
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.65rem',
                color: 'var(--error)',
                fontSize: '1.2rem',
                fontWeight: 800,
                marginBottom: '1.25rem',
                letterSpacing: 0,
              }}
            >
              <AlertTriangle size={26} color="#ff1e27" />
              <span>[RENDER_EXCEPTION_RECOVERED]</span>
            </div>

            <p
              style={{
                color: 'var(--ink)',
                fontSize: '0.86rem',
                lineHeight: 1.6,
                marginBottom: '1.5rem',
              }}
            >
              Komponen mengalami gangguan tak terduga saat memproses data antarmuka. Status sistem telah diamankan untuk mencegah kerusakan data sesi Anda.
            </p>

            {this.state.error && (
              <div
                style={{
                  background: 'var(--page)',
                  border: '1px solid var(--line)',
                  borderLeft: '3px solid var(--error)',
                  padding: '0.85rem 1rem',
                  fontSize: '0.76rem',
                  color: 'var(--error)',
                  textAlign: 'left',
                  overflowX: 'auto',
                  marginBottom: '1.75rem',
                  fontFamily: 'var(--font-sans)',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                  maxHeight: '140px',
                }}
              >
                {this.state.error.toString()}
              </div>
            )}

            <div
              style={{
                display: 'flex',
                gap: '1rem',
                justifyContent: 'center',
                flexWrap: 'wrap',
              }}
            >
              <button
                type="button"
                onClick={this.handleReset}
                style={{
                  background: 'var(--surface-muted)',
                  border: '1px solid var(--ink)',
                  color: 'var(--link)',
                  padding: '0.65rem 1.4rem',
                  cursor: 'pointer',
                  fontWeight: 700,
                  fontSize: '0.8rem',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.5rem',
                  transition: 'all 0.2s ease',
                }}
              >
                <RefreshCw size={14} /> Pulihkan Tampilan
              </button>

              <button
                type="button"
                onClick={this.handleReload}
                style={{
                  background: 'var(--error)',
                  border: '1px solid var(--error)',
                  color: 'var(--ink)',
                  padding: '0.65rem 1.4rem',
                  cursor: 'pointer',
                  fontWeight: 700,
                  fontSize: '0.8rem',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.5rem',
                  transition: 'all 0.2s ease',
                }}
              >
                <RotateCw size={14} /> Muat Ulang Halaman
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
