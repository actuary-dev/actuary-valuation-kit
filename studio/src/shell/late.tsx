import { Component, lazy, type ComponentType, type ReactNode } from "react";
import { request } from "@/api/client";
import { Unread } from "@/components/ui";

/** Asks every two seconds until the server answers. */
async function answering(): Promise<unknown> {
  try {
    return await request("/api/health");
  } catch {
    await new Promise((done) => setTimeout(done, 2000));
    return answering();
  }
}

/** A part of the app in its own file. If the server stops before the file is here, it is fetched when
 * the server answers again. A file that is gone, after an update for example, ends in `Fence`. */
export function late<P>(load: () => Promise<ComponentType<P>>) {
  const fetched = async (tries: number): Promise<{ default: ComponentType<P> }> => {
    try {
      return { default: await load() };
    } catch (error) {
      if (tries === 0) throw error;
      await answering();
      return fetched(tries - 1);
    }
  };
  return lazy(() => fetched(2));
}

/** Keeps a fault in one part of the app from emptying the whole window. */
export class Fence extends Component<{ what: string; children: ReactNode }, { error: unknown }> {
  state = { error: null };
  static getDerivedStateFromError = (error: unknown) => ({ error: error ?? "Unknown fault" });
  render() {
    if (this.state.error === null) return this.props.children;
    return <Unread what={this.props.what} error={this.state.error} retry={() => window.location.reload()} />;
  }
}
