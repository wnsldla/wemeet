import Link from "next/link";


type Props = {
  eyebrow: string;
  title: string;
  description?: string;
  backHref?: string;
  backLabel?: string;
};


export default function PageHeader({ eyebrow, title, description, backHref, backLabel }: Props) {
  return (
    <div className="page-header">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {backHref && <Link className="button button-ghost" href={backHref}>← {backLabel ?? "돌아가기"}</Link>}
    </div>
  );
}

