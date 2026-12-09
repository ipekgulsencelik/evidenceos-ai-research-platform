/** Test-only helpers shared by session unit tests (not a test file itself). */
import type { SessionRecord } from "./oidc-session.ts";
import { RedisSessionRegistry } from "./session-registry.ts";

type Store = ConstructorParameters<typeof RedisSessionRegistry>[0];

export function sessionRecord(overrides: Partial<SessionRecord> = {}): SessionRecord {
  const now = Math.floor(Date.now() / 1000);
  return {
    accessToken: "access-token-kept-server-side",
    accessExpiresAt: now + 300,
    refreshToken: "refresh-token-kept-server-side",
    expiresAt: now + 3600,
    ...overrides,
  };
}

interface SetOptions { NX?: true; XX?: true; EX?: number; PX?: number }

export function fakeStorage() {
  const data = new Map<string, string>();
  const ttl = new Map<string, number>();
  const mock = {
    async set(key: string, value: string, options: SetOptions) {
      if (!options.EX && !options.PX) return null;
      if (options.NX && data.has(key)) return null;
      if (options.XX && !data.has(key)) return null;
      data.set(key, value);
      ttl.set(key, options.EX ?? Math.ceil((options.PX ?? 0) / 1000));
      return "OK";
    },
    async get(key: string) { return data.get(key) ?? null; },
    async expire(key: string, seconds: number) {
      if (!data.has(key)) return 0;
      ttl.set(key, seconds);
      return 1;
    },
    /** Only the compare-and-delete lock release script is supported. */
    async eval(script: string, options: { keys: string[]; arguments: string[] }) {
      if (!script.includes("redis.call('GET', KEYS[1]) == ARGV[1]")) {
        throw new Error("Unexpected Lua script in fake Redis");
      }
      const [key] = options.keys;
      if (data.get(key) !== options.arguments[0]) return 0;
      data.delete(key);
      ttl.delete(key);
      return 1;
    },
    async del(keys: string | string[]) {
      let removed = 0;
      for (const key of Array.isArray(keys) ? keys : [keys]) {
        removed += Number(data.delete(key));
        ttl.delete(key);
      }
      return removed;
    },
  };
  return { data, ttl, registry: new RedisSessionRegistry(mock as unknown as Store) };
}

