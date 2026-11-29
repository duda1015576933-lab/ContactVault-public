import { Component, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/** 兜底：任何页面渲染异常都不让整棵树卸载成白屏。 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="notice notice--seal" role="alert">
          <div>
            <span className="notice__title">这一页出了点问题</span>
            {this.state.error.message}
            <div className="notice__actions">
              <button
                type="button"
                className="btn"
                onClick={() => {
                  this.setState({ error: null });
                  window.location.reload();
                }}
              >
                刷新页面
              </button>
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() => {
                  this.setState({ error: null });
                  window.location.hash = "#/";
                }}
              >
                回到今日
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}