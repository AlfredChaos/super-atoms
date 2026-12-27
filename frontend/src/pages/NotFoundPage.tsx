import { Link } from "react-router-dom";

/** Unknown route fallback. */
export default function NotFoundPage() {
  return (
    <div data-testid="not-found-page" className="flex h-full w-full items-center justify-center p-8">
      <div className="space-y-3 text-center">
        <p className="text-xs font-medium tracking-[0.18em] text-muted-foreground">404</p>
        <h1 className="text-xl font-semibold tracking-tight">页面不存在</h1>
        <p className="text-sm text-muted-foreground">该路由尚未实现，或地址有误。</p>
        <Link to="/" className="inline-block rounded-full bg-primary px-4 py-1.5 text-sm text-primary-foreground">
          返回首页
        </Link>
      </div>
    </div>
  );
}
