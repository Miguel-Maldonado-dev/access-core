import Image from "next/image";

/** Marca del producto: el chip del logo de AccessCore (sobre fondo oscuro). Decorativa. */
export default function BrandMark({ size = 28 }: { size?: number }) {
  return <Image src="/accesscore-chip.png" alt="" width={size} height={size} unoptimized aria-hidden="true" />;
}
