import { Component, Suspense, type ErrorInfo, type ReactNode } from "react";

import { ErrorState, RouteLoading } from "@/components/states";

interface ErrorBoundaryProps {
  children: ReactNode;
  fallback?: ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

/** Catches render/lazy-import failures and offers a clean retry. */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Route error boundary caught:", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      if (this.props.fallback) return this.props.fallback;
      return (
        <div className="flex h-full w-full items-center justify-center p-6">
          <ErrorState
            title="页面加载失败"
            message={this.state.error.message || "未知渲染错误"}
            onRetry={() => this.setState({ error: null })}
          />
        </div>
      );
    }
    return <Suspense fallback={<RouteLoading />}>{this.props.children}</Suspense>;
  }
}
