import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Do not advertise the framework version to clients.
  poweredByHeader: false,
  // `next dev` writes an AGENTS.md into the project by default; this repository
  // keeps its own documentation, so generated agent files are disabled.
  agentRules: false,
  // Without this, Next 16 also writes an "upgrade reminders" AGENTS.md block
  // into the project on every dev start. Next logs the flag as an experimental
  // setting on startup; that line is expected and cheaper than the file.
  experimental: {
    agentUpgrade: false,
  },
};

export default nextConfig;
