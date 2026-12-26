// What the core sends to the panel. The core's side is core/main.py and approval_view.py.
export type Step = {
  operation_id: string; tool: string; state: string; grade: string | null; detail: string | null;
};
export type Value = { field: string; value: string; came_from?: string; now?: string };
export type Approval = {
  approval_id: string; fingerprint: string; action: string; application: string; record: string;
  values: Value[]; can_be_undone: string; why_asked: string[]; warnings: string[];
};
export type View = {
  stopped: boolean;
  model: string | null;
  shortcut: string | null;
  waiting: Approval[];
  task: { task_id: string; status: string; request: string; steps: Step[] } | null;
};
export type Bridge = {
  onView(f: (v: View | null) => void): void;      // null: the core cannot be reached
  onOpen(f: (open: boolean) => void): void;
  setOpen(open: boolean): void;
  setSize(width: number, height: number): void;
  start(request: string): Promise<{ task_id?: string; refused?: string }>;
  listen(on: boolean): Promise<unknown>;          // the microphone is refused at all other times
  hear(pcm: string, more: boolean): Promise<{ text?: string; refused?: string }>;
  decide(approvalId: string, fingerprint: string, approve: boolean): Promise<unknown>;
  stop(): Promise<boolean>;
  clearStop(): Promise<unknown>;
  checkAgain(operationId: string): Promise<unknown>;
  quit(): Promise<unknown>;
};
