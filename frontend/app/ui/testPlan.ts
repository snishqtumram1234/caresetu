import type { Plan } from "./api";

// A small plan shaped like GET /api/care-plans/{id}, for component tests.
const text =
  "1 TAB. ECOSPRIN AV 75/20 MG NIGHT\n" + // 0-33
  "2 TAB. CLOPIDOGREL 75 MG MORNING\n" + // 34-66
  "IF RBS > 300 MG/DL\n"; // 67-85

export function testPlan(): Plan {
  return {
    id: "plan-1",
    document_id: "doc-1",
    version: 1,
    status: "needs_review",
    needs_human_review: true,
    review: ["not read (no LLM): STOP/HOLD medicines in text"],
    unread_text: true,
    no_table: false,
    general_flags: ["not read (no LLM): STOP/HOLD medicines in text"],
    document: { filename: "FAKE01.txt", text },
    lines: [
      {
        line_id: "CL010",
        clause_id: "CL010",
        kind: "medicine",
        en: {
          action: "Start taking",
          what: "TAB. ECOSPRIN AV",
          how_much: "Take 75/20 mg",
          when: "once daily (night)",
          how_long: "for 30 days",
          note: "",
        },
        hi: {
          action: "यह दवाई शुरू करें",
          what: "TAB. ECOSPRIN AV",
          how_much: "75/20 मिलीग्राम खाएं",
          when: "दिन में एक बार (रात)",
          how_long: "30 दिन तक",
          note: "",
        },
        source: { start: 0, end: 33 },
        flags: [],
      },
      {
        line_id: "CL011",
        clause_id: "CL011",
        kind: "medicine",
        en: {
          action: "Start taking",
          what: "TAB. CLOPIDOGREL",
          how_much: "Take 75 mg",
          when: "once daily (morning)",
          how_long: "for 30 days",
          note: "",
        },
        hi: {
          action: "यह दवाई शुरू करें",
          what: "TAB. CLOPIDOGREL",
          how_much: "75 मिलीग्राम खाएं",
          when: "दिन में एक बार (सुबह)",
          how_long: "30 दिन तक",
          note: "",
        },
        source: { start: 34, end: 66 },
        flags: ["DOSE_CHANGED: 75 vs 150"],
      },
      {
        line_id: "CL020",
        clause_id: "CL020",
        kind: "free_text",
        en: { text: "IF RBS > 300 MG/DL" },
        hi: { text: null },
        source: { start: 67, end: 85 },
        source_text: "IF RBS > 300 MG/DL",
        flags: [],
      },
    ],
  };
}
