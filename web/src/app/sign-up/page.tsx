import { AccountPage } from "@/components/customer-account";

export const metadata = { title: "Sign Up", robots: { index: false } };

export default function Page() {
  return <AccountPage mode="register" />;
}
