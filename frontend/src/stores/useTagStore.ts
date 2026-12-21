import { create } from "zustand";
import { mutationBus } from "./mutationBus";

// Manual edits are visible immediately to every tag view in this session.
// Tag services announce changes on the mutation bus ("tag:changed"); this
// counter mirrors them for views that key their refresh off a version.
export const useTagStore = create<{ version: number }>(() => ({ version: 0 }));

mutationBus.subscribe((event) => {
  if (event.type === "tag:changed") {
    useTagStore.setState((state) => ({ version: state.version + 1 }));
  }
});
