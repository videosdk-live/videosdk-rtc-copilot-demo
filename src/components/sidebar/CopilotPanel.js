import React from "react";
import { ExclamationTriangleIcon, SparklesIcon } from "@heroicons/react/24/outline";
import { useMeetingAppContext } from "../../MeetingAppContextDef";

// Must match TOPIC_KEYS in copilot-backend/copilot.py
const TOPIC_LABEL = {
  course: "Course",
  university: "University",
  admission: "Admission",
  cost: "Total cost",
  funding_gap: "Funding gap",
  co_applicant: "Co-applicant",
  co_applicant_income: "Co-applicant income",
  existing_loans: "Existing loans",
  collateral: "Collateral",
  academics: "Academics",
  career_plan: "Career plan",
  documents: "Documents",
};
const topicLabel = (key) => TOPIC_LABEL[key] || key;

function SuggestionCard({ suggestion }) {
  return (
    <div className="rounded-lg bg-gray-700 border border-purple-350/40 p-3">
      <p className="text-white text-sm leading-snug font-medium">{suggestion.next}</p>
      {suggestion.insight && (
        <p className="text-gray-300 text-xs mt-1.5">{suggestion.insight}</p>
      )}
      {suggestion.alternatives?.length > 0 && (
        <div className="mt-2">
          <p className="text-[11px] uppercase tracking-wide text-gray-900">Or ask</p>
          <ul className="mt-0.5 flex flex-col gap-1">
            {suggestion.alternatives.map((alt, i) => (
              <li key={i} className="text-xs text-gray-200 leading-snug">
                {alt}
              </li>
            ))}
          </ul>
        </div>
      )}
      {suggestion.flags?.length > 0 && (
        <ul className="mt-2 flex flex-col gap-1">
          {suggestion.flags.map((flag, i) => (
            <li key={i} className="flex items-start gap-1 text-xs text-yellow-150">
              <ExclamationTriangleIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{flag}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ProfileCard({ facts = [], open = [] }) {
  if (facts.length === 0 && open.length === 0) return null;
  return (
    <section aria-label="Applicant profile" className="px-3 py-3">
      <h3 className="text-xs uppercase tracking-wide text-gray-900 mb-1">Known so far</h3>
      {facts.length > 0 ? (
        <dl className="grid grid-cols-[auto,1fr] gap-x-2 gap-y-0.5 text-xs">
          {facts.map(({ topic, value }) => (
            <React.Fragment key={topic}>
              <dt className="text-gray-900">{topicLabel(topic)}</dt>
              <dd className="text-white">{value}</dd>
            </React.Fragment>
          ))}
        </dl>
      ) : (
        <p className="text-xs text-gray-900">Nothing yet.</p>
      )}
      {open.length > 0 && (
        <>
          <h3 className="text-xs uppercase tracking-wide text-gray-900 mt-2 mb-1">Still to cover</h3>
          <ul className="flex flex-wrap gap-1">
            {open.map((topic) => (
              <li key={topic} className="text-[11px] text-gray-200 bg-gray-650 rounded px-1.5 py-0.5">
                {topicLabel(topic)}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

export function CopilotPanel({ panelHeight }) {
  const { copilotSuggestions } = useMeetingAppContext();
  const [latest, ...earlier] = copilotSuggestions;

  return (
    <div className="flex flex-col bg-gray-750 overflow-y-auto" style={{ height: panelHeight }}>
      <section aria-label="Suggested next question" className="p-3 border-b border-gray-650">
        <h3 className="flex items-center gap-1 text-xs uppercase tracking-wide text-gray-900 mb-2">
          <SparklesIcon className="h-4 w-4" aria-hidden="true" />
          Suggested next
        </h3>
        <div aria-live="polite">
          {latest ? (
            <SuggestionCard suggestion={latest} />
          ) : (
            <p className="text-sm text-gray-900">
              Listening. A suggestion appears after the student answers.
            </p>
          )}
        </div>
        {earlier.length > 0 && (
          <details className="mt-2">
            <summary className="text-xs text-gray-900 cursor-pointer select-none">
              Earlier suggestions ({earlier.length})
            </summary>
            <ul className="mt-1 flex flex-col gap-1">
              {earlier.map((s) => (
                <li key={s.id} className="text-xs text-gray-300">
                  {s.next}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      <ProfileCard facts={latest?.facts} open={latest?.open} />
    </div>
  );
}
