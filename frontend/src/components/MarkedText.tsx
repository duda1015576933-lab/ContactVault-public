import { Fragment } from "react";
import { splitByKeywords } from "../format";

interface MarkedTextProps {
  text: string;
  query: string;
}

export function MarkedText({ text, query }: MarkedTextProps) {
  const keywords = query
    .split(/\s+/)
    .map((word) => word.toLocaleLowerCase())
    .filter(Boolean);

  if (keywords.length === 0) return <>{text}</>;

  return (
    <>
      {splitByKeywords(text, query).map((part, index) =>
        part && keywords.includes(part.toLocaleLowerCase()) ? (
          <mark key={index}>{part}</mark>
        ) : (
          <Fragment key={index}>{part}</Fragment>
        )
      )}
    </>
  );
}