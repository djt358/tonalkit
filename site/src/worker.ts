// tonalkit.tech's Worker (R131). Static assets serve every path except POST /contribute/upload
// (wrangler.jsonc `run_worker_first`), which stores a volunteer's bundle in the private R2 bucket.
import { UPLOAD_PATH } from "./upload/bundle";
import { handleUpload, type UploadEnv } from "./upload/handler";

export interface Env extends UploadEnv {
  ASSETS: { fetch(request: Request): Promise<Response> };
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (new URL(request.url).pathname === UPLOAD_PATH) return handleUpload(request, env);
    return env.ASSETS.fetch(request);
  },
};
