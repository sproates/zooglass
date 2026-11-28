/** Startup policies used by configured scenarios; ZooGlass validates their semantics. */
export interface RuntimeField {
  sourceId?: string;
  type?: string;
  inputs?: { sourceId: string; type: string }[];
  mode:
    | "arrival"
    | "latestBySequence"
    | "historyBySequence"
    | "activeFacts"
    | "sumActiveFacts";
  property?: string;
  facts?: {
    revision: "latestFactRevision" | "firstFact";
    maxRetainedFacts: number;
    minimumBirthSequence: number;
  };
  conflict?: { mode: "sourcePriority"; sources: string[] };
  late?: { mode: "acceptLate" | "rejectBehindWatermark" };
  freshness?: { mode: "receiptAge"; staleAfterMillis: number };
}

export interface RuntimeView {
  id: string;
  fields: Record<string, RuntimeField>;
  entities?: Record<
    string,
    | { mode: "envelopeEntity" }
    | { mode: "lookupEntity"; keys: Record<string, string> }
  >;
  publication?:
    | { mode: "publishPartial" }
    | {
        mode: "requireContributions";
        fields: string[];
        maxPendingEntities: number;
      };
}

export type OutputExecution =
  | { mode: "inline" }
  | {
      mode: "parallelOutput";
      workers: number;
      maxSessions: number;
      pendingMessagesPerSession: number;
      maxSnapshotNodes: number;
      maxSnapshotUtf16Units: number;
      maxPreparedBytes: number;
    };

export interface RuntimeConfiguration {
  contractVersion: 2;
  storage: "memory" | "sqlite";
  maxStreams: number;
  identityWindow: number;
  maxHistoryEntries: number;
  sources: {
    id: string;
    epoch: string;
    progress?: {
      mode: "contiguousSequence";
      startSequence: number;
      maxReceivedRanges: number;
      maxMissingRanges: number;
    };
  }[];
  views: RuntimeView[];
  delivery?: {
    recovery?: "freshSnapshot";
    slowClient?: "disconnectOnOverflow" | "coalesceLatestState";
    maxQueuedMessages?: number;
    maxQueuedBytes?: number;
    execution?: OutputExecution;
  };
}
