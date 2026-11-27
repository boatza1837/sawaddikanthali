import {db} from "@/lib/db";
import {ensure} from "@/lib/errors";

export type FeedCursor={time:string;id:string};
export async function connextFeed(after:FeedCursor|undefined,tracked:string[]){
 const cutoff=new Date(Date.now()-86400000);
 const from=after?new Date(after.time):new Date(Date.now()-20*60000);
 ensure(Number.isFinite(from.getTime())&&from.getTime()<=Date.now()+60000,"INVALID_CURSOR",400);
 const created=await db.topupIntent.findMany({where:{provider:"connext",createdAt:{gte:cutoff},OR:[{createdAt:{gt:from}},...(after?[{createdAt:from,id:{gt:after.id}}]:[])]},orderBy:[{createdAt:"asc"},{id:"asc"}],take:100,include:{wallet:{select:{user:{select:{name:true,id:true}}}}}});
 const updates=tracked.length?await db.topupIntent.findMany({where:{provider:"connext",id:{in:tracked}},include:{wallet:{select:{user:{select:{name:true,id:true}}}}}}):[];
 const present=(x:(typeof created)[number])=>({id:x.id,amount:x.amount,requestedAmount:x.requestedAmount,status:x.status,createdAt:x.createdAt.toISOString(),expiresAt:x.expiresAt.toISOString(),member:x.wallet.user.name?.trim()||`สมาชิก ${x.wallet.user.id.slice(-8)}`});
 const last=created.at(-1);
 return {created:created.map(present),updates:updates.map(present),cursor:last?{time:last.createdAt.toISOString(),id:last.id}:after??{time:from.toISOString(),id:""},more:created.length===100};
}
