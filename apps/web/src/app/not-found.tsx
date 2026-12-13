import { StatusMessage } from "@/components/StatusMessage";

export default function NotFound() {
  return (
    <StatusMessage heading="h1" title="Page not found" action={{ href: "/", label: "Go to the front page" }}>
      There is no page at this address. The map now lives at /map.
    </StatusMessage>
  );
}
