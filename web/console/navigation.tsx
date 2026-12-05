// Adapt the shared Next pages to the packaged browser router.
import { Link as RouterLink, useLocation, useNavigate, useParams as routerParams } from "react-router-dom";
import type { AnchorHTMLAttributes } from "react";
export function usePathname() { return useLocation().pathname; }
export function useSearchParams() { return new URLSearchParams(useLocation().search); }
export function useParams<T>() { return routerParams() as T; }
export function useRouter() {
  const navigate = useNavigate();
  return { push: (path: string) => navigate(path), replace: (path: string) => navigate(path, { replace: true }) };
}
export default function Link({ href, prefetch: _prefetch, ...props }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string; prefetch?: boolean | null }) {
  return <RouterLink to={href} {...props} />;
}
