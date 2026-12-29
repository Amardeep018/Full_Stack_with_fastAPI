function PageHeader({ title, description, breadcrumbs, actions }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        {breadcrumbs && <div className="mb-2 text-xs text-gray-500">{breadcrumbs}</div>}
        <h2 className="text-2xl font-bold tracking-tight text-gray-900">
          {title}
        </h2>
        {description && (
          <p className="mt-1.5 text-sm text-gray-500">{description}</p>
        )}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2">{actions}</div>
      )}
    </div>
  );
}

export default PageHeader;
