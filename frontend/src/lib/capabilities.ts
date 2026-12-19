/**
 * Human copy for the agent's tool registry.
 *
 * The capability list a person reads is *derived from* `GET /api/agent/tools/`,
 * never written out by hand here. That endpoint reads the real registry, so a
 * tool a role cannot call is never described to them, and a tool added to the
 * backend cannot be silently missing from the interface -- an unmapped name
 * still renders, with the server's own description, under "Also available".
 *
 * Two audiences read this page. A clinician wants to know what they can ask
 * for; a reviewer wants to see that role filtering is real. So the friendly
 * view is the default and the raw registry sits behind a toggle, rather than
 * one of them being deleted.
 */

import type { ToolInfo } from "./api";

export interface Capability {
  /** What it does, in the user's terms. */
  label: string;
  /** Something they can actually type. Chat's real failure is the blank box. */
  say: string;
}

/**
 * Overrides for tools whose meaning depends on who is asking.
 *
 * Three tools are exposed to both roles and mean different things to each.
 * `list_appointments` returns a patient's own visits and a doctor's booked
 * clinic; `list_prescriptions` returns what a patient takes and what a doctor
 * wrote. Describing both with one sentence told doctors about "medicines you
 * have been prescribed", which is not what the tool returns for them.
 */
const DOCTOR_COPY: Record<string, Capability> = {
  list_appointments: {
    label: "Appointments booked with you",
    say: "What appointments are booked with me this week?",
  },
  list_diagnoses: {
    label: "Diagnoses you have recorded",
    say: "What diagnoses have I recorded recently?",
  },
  list_prescriptions: {
    label: "Prescriptions you have written",
    say: "What have I prescribed recently?",
  },
  cancel_appointment: {
    label: "Cancel a visit",
    say: "Cancel appointment 4",
  },
};

/** Keyed by the tool name the registry uses. The patient reading. */
const COPY: Record<string, Capability> = {
  list_my_queue: {
    label: "See who is coming today",
    say: "What's on my list today?",
  },
  patient_summary: {
    label: "Open the chart for one of your visits",
    say: "Show me the chart for appointment 7",
  },
  record_diagnosis: {
    label: "Record a diagnosis",
    say: "Record a diagnosis of acute bronchitis for appointment 7",
  },
  write_prescription: {
    label: "Prescribe a medicine",
    say: "Prescribe amoxicillin, 500 mg three times a day, for 5 days",
  },
  complete_appointment: {
    label: "Close a visit",
    say: "Close appointment 7, reviewed and discharged",
  },
  list_appointments: {
    label: "Your appointments",
    say: "When is my next appointment?",
  },
  list_diagnoses: {
    label: "Diagnoses on your record",
    say: "What diagnoses are on my record?",
  },
  list_prescriptions: {
    label: "Medicines you have been prescribed",
    say: "What medicines am I on?",
  },
  book_appointment: {
    label: "Book a visit",
    say: "Book me with a cardiologist in Kathmandu",
  },
  cancel_appointment: {
    label: "Cancel a visit",
    say: "Cancel my appointment on Friday",
  },
  lookup_disease: {
    label: "Look up a condition",
    say: "What does the reference table say about asthma?",
  },
  lookup_medicine: {
    label: "Look up a medicine",
    say: "What is salbutamol used for?",
  },
  find_doctors: {
    label: "Find a doctor",
    say: "Find a dermatologist in Pokhara",
  },
  find_hospitals: {
    label: "Find a hospital",
    say: "Which hospitals are in Lalitpur?",
  },
  list_doctor_availability: {
    label: "Check which times are already taken",
    say: "What times are taken for Dr. Rai on Thursday?",
  },
};

interface GroupSpec {
  id: string;
  title: string;
  /** Shown only when the group has something in it. */
  note?: string;
  tools: string[];
}

/**
 * Grouped by what the person is trying to do, not by which table the data is
 * in. Ordered once for everyone: a group with no available tools disappears,
 * so a patient simply never sees the two clinic groups.
 */
const GROUPS: GroupSpec[] = [
  {
    id: "clinic",
    title: "Your clinic today",
    tools: ["list_my_queue", "patient_summary"],
  },
  {
    id: "writeup",
    title: "Writing up a visit",
    note: "Each of these asks you to confirm before anything is saved.",
    tools: ["record_diagnosis", "write_prescription", "complete_appointment"],
  },
  {
    id: "records",
    title: "Records",
    tools: ["list_appointments", "list_diagnoses", "list_prescriptions"],
  },
  {
    id: "care",
    title: "Arranging care",
    note: "Asks you to confirm before anything changes.",
    tools: ["book_appointment", "cancel_appointment"],
  },
  {
    id: "lookup",
    title: "Looking things up",
    tools: [
      "lookup_disease",
      "lookup_medicine",
      "find_doctors",
      "find_hospitals",
      "list_doctor_availability",
    ],
  },
];

export interface CapabilityGroup {
  id: string;
  title: string;
  note?: string;
  items: Array<{ tool: ToolInfo; copy: Capability }>;
}

/**
 * Turn the server's tool list into reader-facing groups.
 *
 * Anything the registry exposes that has no copy here still appears, under
 * "Also available", carrying the server's own description. Falling back
 * rather than filtering is deliberate: a new backend tool showing up with
 * plain wording is a small blemish, whereas one quietly absent from the list
 * would make this page lie about what the agent can do.
 */
export function groupCapabilities(tools: ToolInfo[], role?: string): CapabilityGroup[] {
  const clinician = role === "doctor" || role === "admin";
  const copyFor = (name: string): Capability =>
    (clinician && DOCTOR_COPY[name]) || COPY[name];
  const byName = new Map(tools.map((t) => [t.name, t]));
  const placed = new Set<string>();
  const groups: CapabilityGroup[] = [];

  for (const spec of GROUPS) {
    const items = [];
    for (const name of spec.tools) {
      const tool = byName.get(name);
      if (!tool) continue;          // not available to this role
      placed.add(name);
      items.push({ tool, copy: copyFor(name) });
    }
    if (items.length) {
      groups.push({ id: spec.id, title: spec.title, note: spec.note, items });
    }
  }

  const leftovers = tools.filter((t) => !placed.has(t.name));
  if (leftovers.length) {
    groups.push({
      id: "other",
      title: "Also available",
      items: leftovers.map((tool) => ({
        tool,
        copy: { label: tool.description, say: "" },
      })),
    });
  }

  return groups;
}

/**
 * The boundary, said to the person it applies to.
 *
 * The server's ``scope.describe()`` is phrased for the system prompt -- "a
 * doctor, who may read only their own patients' records" is written *about*
 * the caller, in the third person, because that is what the model needs. Said
 * back to the doctor it reads as the software being defensive. Same fact,
 * addressed to them instead.
 *
 * It is worth saying at all: in a clinical tool, stating the boundary plainly
 * builds trust. Only the phrasing was wrong.
 */
export function friendlyScope(role: string | undefined): string {
  if (role === "doctor") {
    return "I can read the records of patients you have appointments with.";
  }
  if (role === "admin") {
    return "You can read any record here, and change none of them.";
  }
  return "I can read your own records, and nobody else's.";
}
