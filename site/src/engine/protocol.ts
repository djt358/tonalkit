// Messages between the page and the engine worker. The page never loads the engine itself.

export type FakeScenario = "auto" | "good" | "advice" | "not-measured";

export type ToWorker =
  | { type: "warm" }
  | {
      type: "analyse";
      id: number;
      /** 16 kHz mono floats; transferred, not copied. */
      pcm: Float32Array;
      sampleRate: 16000;
      /** The AssessRequest JSON. */
      request: string;
      /** Dev builds with the fake engine only: which canned result to give. */
      fake?: FakeScenario;
    };

export type FromWorker =
  | { type: "progress"; id: number; stage: "loading" | "measuring" }
  | { type: "result"; id: number; json: string }
  | { type: "error"; id: number; message: string };
