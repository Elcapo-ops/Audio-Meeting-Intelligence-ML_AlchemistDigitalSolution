import { cn } from "@/lib/cn";

export function initialsFor(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const first = parts[0];
  if (!first) return "MI";
  if (parts.length === 1) return first.slice(0, 2).toUpperCase();
  const last = parts[parts.length - 1] ?? first;
  return `${first.charAt(0)}${last.charAt(0)}`.toUpperCase();
}

export function Avatar({
  name,
  size = "md",
  tone = "accent",
  className,
}: {
  name: string;
  size?: "sm" | "md";
  tone?: "accent" | "inverse";
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "grid shrink-0 place-items-center rounded-full font-semibold",
        tone === "inverse" ? "bg-white/10 text-white" : "bg-accent-soft text-accent",
        size === "sm" ? "size-7 text-[10px]" : "size-9 text-xs",
        className,
      )}
    >
      {initialsFor(name)}
    </span>
  );
}
