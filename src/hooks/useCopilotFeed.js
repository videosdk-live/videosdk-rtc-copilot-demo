import { usePubSub } from "@videosdk.live/react-sdk";
import { useMeetingAppContext } from "../MeetingAppContextDef";

// Must match copilot-backend/config.py. The bot publishes these with
// sendOnly: [underwriterId], so only the underwriter's client receives them.
const COPILOT_TOPICS = {
  TRANSCRIPT: "COPILOT_TRANSCRIPT",
  SUGGESTION: "COPILOT_SUGGESTION",
};

const MAX_SUGGESTIONS = 5;
const PUBSUB_PROPS = { bufferMessages: false, oldMessageLimit: 0 };

// Collects the copilot's transcript and suggestions into app context. Mounted once for the whole
// meeting, so nothing is lost while the Copilot panel is closed.
export function useCopilotFeed() {
  const { setCopilotTurns, setCopilotSuggestions } = useMeetingAppContext();

  usePubSub(
    COPILOT_TOPICS.TRANSCRIPT,
    {
      onMessageReceived: ({ payload }) => {
        if (!payload?.id) return;
        setCopilotTurns((turns) => {
          const next = turns.filter((t) => t.id !== payload.id);
          next.push(payload);
          next.sort((a, b) => a.start - b.start);
          return next.slice(-20);
        });
      },
    },
    PUBSUB_PROPS
  );

  usePubSub(
    COPILOT_TOPICS.SUGGESTION,
    {
      onMessageReceived: ({ payload }) => {
        if (!payload?.next) return;
        // The question arrives first (partial), the full card right after;
        // never let a late partial replace the full card.
        setCopilotSuggestions((list) => {
          const existing = list.find((s) => s.id === payload.id);
          if (existing && !existing.partial && payload.partial) return list;
          return [payload, ...list.filter((s) => s.id !== payload.id)].slice(
            0,
            MAX_SUGGESTIONS
          );
        });
      },
    },
    PUBSUB_PROPS
  );
}
