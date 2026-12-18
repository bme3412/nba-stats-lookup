import type { Metadata } from "next";
import Desk from "./desk";

export const metadata: Metadata = { alternates: { canonical: "/" } };

export default function Home() {
  return <Desk />;
}
