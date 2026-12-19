export const homeFor = role => ({
  student: '/dashboard/student', instructor: '/dashboard/instructor',
  parent: '/family',
}[role] || '/operations?page=dashboard');
