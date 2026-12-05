// What a Requests panel without props.repo does when the focus lands on a project, and the
// checkout its actions run in. Kept free of Herdr imports so the tests run it under Node.

import { sameRepo, checkoutOf } from "./lib.js";

// follow: the project on screen; found: the one the focused place resolved to (or null).
//   "same"      the same repo in the same checkout: nothing to do
//   "checkout"  the same repo in another checkout: only the folder actions use changes
//   "repo"      another repo, or none: clear the lists and show it
export function landing(follow, found) {
  if (!sameRepo(found, follow)) return "repo";
  return (found.folder ?? null) === (follow.folder ?? null) ? "same" : "checkout";
}

// The checkout the panel works in: props.folder (or the space holding the repo) when
// pinned, else the folder of the project the focus resolved to.
export const folderOf = ({ pinned, project, folder, spaces }) =>
  (pinned ? checkoutOf(folder, spaces, project.on, project.repo) : (project.folder ?? null));
