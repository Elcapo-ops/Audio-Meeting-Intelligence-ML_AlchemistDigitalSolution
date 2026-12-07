import Link from "next/link";
import { SearchX } from "lucide-react";

import { ButtonLink } from "@/components/ui/Button";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-lg rounded-xl border border-line bg-surface p-8 text-center shadow-card">
      <span className="mx-auto grid size-12 place-items-center rounded-xl bg-surface-muted text-muted">
        <SearchX aria-hidden="true" className="size-6" />
      </span>
      <p className="mt-4 text-xs font-semibold tracking-widest text-accent uppercase">404</p>
      <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">Page not found</h1>
      <p className="mt-2 text-sm leading-relaxed text-muted">
        The page you requested does not exist. It may have been removed, or the link is
        out of date.
      </p>
      <div className="mt-6 flex items-center justify-center gap-2">
        <ButtonLink href="/">Back to dashboard</ButtonLink>
        <Link
          href="/meetings"
          className="rounded-lg px-3 py-2 text-sm font-medium text-muted hover:bg-surface-muted hover:text-ink"
        >
          Browse meetings
        </Link>
      </div>
    </div>
  );
}
