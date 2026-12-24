// Production reads exact extracted Git blobs; development still uses git show.
import {execFileSync} from "node:child_process";
import {readFileSync,realpathSync} from "node:fs";
import {resolve,join,relative,isAbsolute} from "node:path";
import {createHash} from "node:crypto";
const REV="ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
export function referenceSource(root,revision,path){
 if(revision!==REV)throw Error("Unexpected reference revision");
 const bundle=process.env.ETTERNA_TRACKER_BUNDLE;
 if(!bundle)return execFileSync("git",["-C",root,"show",REV+":"+path],{encoding:"utf8",maxBuffer:4*1024*1024});
 // Win32: JS realpathSync can lstat a bare drive (C:) on a different
 // working volume. Native realpath normalizes absolute paths and resolves links.
 const canonical=realpathSync.native;
 const expected=canonical(join(bundle,"reference-mania-hub"));
 if(canonical(root)!==expected)throw Error("Packaged reference path cannot be overridden");
 const m=JSON.parse(readFileSync(join(expected,"reference-manifest.json"),"utf8"));
 if(m.revision!==REV||!Object.hasOwn(m.files,path))throw Error("Missing pinned reference source");
 const file=canonical(resolve(expected,path)),rel=relative(expected,file);
 if(rel.startsWith("..")||isAbsolute(rel))throw Error("Reference path escaped runtime");
 const bytes=readFileSync(file);
 if(createHash("sha256").update(bytes).digest("hex")!==m.files[path])throw Error("Reference source hash differs: "+path);
 return bytes.toString("utf8");
}
