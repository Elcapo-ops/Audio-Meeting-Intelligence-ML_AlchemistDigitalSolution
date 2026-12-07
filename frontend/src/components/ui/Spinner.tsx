import { Loader2 } from "lucide-react";

export function Spinner({ className = "size-3.5" }: { className?: string }) {
  return (
    <Loader2
      aria-hidden="true"
      className={`${className} animate-spin`}
    />
  );
}
