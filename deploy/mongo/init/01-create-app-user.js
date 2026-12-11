// Runs once, when the MongoDB data volume is first created.
// The application connects as a user that can only read and write its own
// database; the root account is used for nothing else.
const dbName = process.env.MONGO_APP_DB || "agriculture_db";
const user = process.env.MONGO_APP_USER;
const pwd = process.env.MONGO_APP_PASSWORD;
if (!user || !pwd) {
  throw new Error("MONGO_APP_USER and MONGO_APP_PASSWORD must be set");
}
db.getSiblingDB(dbName).createUser({
  user,
  pwd,
  roles: [{ role: "readWrite", db: dbName }],
});
print(`created application user for ${dbName}`);
