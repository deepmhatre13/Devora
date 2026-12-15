import React from "react";
import styles from "./Button.module.css";

export function Button({
  variant = "primary",
  size = "md",
  type = "button",
  className = "",
  children,
  ...props
}) {
  const sizeClass = size === "sm" ? styles.sm : "";
  return (
    <button
      type={type}
      className={`${styles.btn} ${styles[variant] || styles.primary} ${sizeClass} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
