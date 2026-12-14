import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { UPLOAD_PATH } from "../src/upload/bundle";
import worker from "../src/worker";

const config = JSON.parse(
  readFileSync(join(import.meta.dir, "../wrangler.jsonc"), "utf8")
    .split("\n")
    .filter((l) => !l.trim().startsWith("//"))
    .join("\n"),
);

function env() {
  const assets: string[] = [];
  return {
    assets,
    env: {
      ASSETS: {
        async fetch(r: Request) {
          assets.push(new URL(r.url).pathname);
          return new Response("asset");
        },
      },
      UPLOADS: { put: async () => ({}) },
      UPLOAD_LIMIT: { limit: async () => ({ success: true }) },
    },
  };
}

describe("the Worker", () => {
  test("hands the upload path to the upload handler", async () => {
    const { env: e, assets } = env();
    const res = await worker.fetch(new Request(`https://tonalkit.tech${UPLOAD_PATH}`), e);
    expect(res.status).toBe(405);
    expect(assets).toEqual([]);
  });

  test("everything else is the static assets, untouched", async () => {
    const { env: e, assets } = env();
    for (const p of ["/", "/demo", "/contribute/app/", "/contribute/uploads", `${UPLOAD_PATH}/x`]) {
      const res = await worker.fetch(new Request(`https://tonalkit.tech${p}`), e);
      expect(await res.text()).toBe("asset");
    }
    expect(assets).toHaveLength(5);
  });
});

describe("wrangler.jsonc", () => {
  test("runs the Worker first only for the upload path", () => {
    expect(config.main).toBe("src/worker.ts");
    expect(config.assets.binding).toBe("ASSETS");
    expect(config.assets.run_worker_first).toEqual([UPLOAD_PATH]);
  });

  test("binds the private bucket and the rate limiter the handler uses", () => {
    expect(config.r2_buckets).toEqual([{ binding: "UPLOADS", bucket_name: "tonalkit-volunteer-uploads" }]);
    expect(config.ratelimits).toHaveLength(1);
    expect(config.ratelimits[0].name).toBe("UPLOAD_LIMIT");
    expect(config.ratelimits[0].simple.period).toBe(60);
    expect(config.ratelimits[0].simple.limit).toBeLessThanOrEqual(10);
  });

  test("keeps no request logs: observability off", () => {
    expect(config.observability).toEqual({ enabled: false });
  });
});
