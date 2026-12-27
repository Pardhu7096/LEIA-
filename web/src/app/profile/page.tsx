import { AccountPage } from "@/components/customer-account";

export const metadata = { title: "My Profile", robots: { index: false } };

export default function Page() {
  return <AccountPage mode="profile" />;
}
