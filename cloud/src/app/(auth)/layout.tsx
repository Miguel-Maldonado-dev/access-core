import Image from "next/image";

/** Páginas de acceso (sin sesión o con el enlace de recuperación): misma composición que el login del panel local. */
export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <main className="grid min-h-screen md:grid-cols-[1fr_28rem]">
      <section className="hidden flex-col justify-between bg-ink p-12 text-white md:flex">
        <Image src="/accesscore-logo.png" alt="AccessCore" width={220} height={160} unoptimized priority />
        <div>
          <p className="max-w-md text-lg text-white/70">
            Instalaciones, paneles y accesos de tus fraccionamientos, desde un solo lugar.
          </p>
        </div>
      </section>
      <section className="flex items-center bg-surface px-4 py-10 sm:px-8">
        <div className="w-full">
          <p className="mb-10 md:hidden">
            <span className="inline-block rounded bg-ink px-3 py-2">
              <Image src="/accesscore-logo-h.png" alt="AccessCore" width={130} height={24} unoptimized />
            </span>
          </p>
          {children}
        </div>
      </section>
    </main>
  );
}
