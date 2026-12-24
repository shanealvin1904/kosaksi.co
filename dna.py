"""Character DNA: which video game character you are, from how you play.

Reads the play journal and works out five traits (0-100):
  grit        long, focused sessions
  loyalty     how much of your time goes to your favourite game
  curiosity   how many different games and kinds of games you play
  night       how much you play late at night
  dedication  how many hours you've put in overall
plus the kinds of games you play (open world, shooters, sports...). Each character has the kinds of games
they live in and the traits they're known for; the closest one is your match. The reasons and your story
arc are written from your own numbers.
"""
import math
import re
import time

READY_MINUTES = 60          # DNA forms after an hour of play
ARC_HOURS = [0, 10, 40, 120]

TRAITS = {
    "grit":       "Grit",
    "loyalty":    "Loyalty",
    "curiosity":  "Curiosity",
    "night":      "Night owl",
    "dedication": "Dedication",
}

# kinds of games, found in the genre names from Wikidata / Steam / RAWG
GENRE_WORDS = [
    ("open",      r"open[- ]world"),
    ("sandbox",   r"sandbox"),
    ("rpg",       r"role[- ]playing|\brpg\b"),
    ("shooter",   r"shooter|battle royale|\bfps\b|first-person|tactical"),
    ("sports",    r"sport|football|soccer|cricket|basketball|tennis|golf"),
    ("racing",    r"racing|driving"),
    ("strategy",  r"strategy|\b4x\b|tactics|real-time"),
    ("stealth",   r"stealth"),
    ("survival",  r"survival|horror"),
    ("adventure", r"adventure"),
    ("fighting",  r"fighting|beat 'em up"),
    ("puzzle",    r"puzzle|arcade|maze|match-3|casual"),
    ("action",    r"action|hack and slash"),
    ("platform",  r"platform"),
]
GENRE_NAMES = {"open": "open-world", "sandbox": "sandbox", "rpg": "role-playing", "shooter": "shooter",
               "sports": "sports", "racing": "racing", "strategy": "strategy", "stealth": "stealth",
               "survival": "survival", "adventure": "adventure", "action": "action", "platform": "platformer",
               "fighting": "fighting", "puzzle": "arcade and puzzle"}
# games people often add without genres (custom games, mobile titles)
KNOWN = [
    (r"bgmi|battlegrounds mobile|pubg|free ?fire|valorant|call of duty|\bcod\b|apex|fortnite|counter[- ]strike|\bcs2?\b|overwatch|rainbow six|warzone|halo", "shooter"),
    (r"fifa|\bea (sports )?fc\b|efootball|\bpes\b|cricket|nba ?2k|\bwwe\b", "sports"),
    (r"minecraft|terraria|roblox", "sandbox"),
    (r"forza|need for speed|asphalt|gran turismo|\bf1\b|the crew", "racing"),
    (r"gta|grand theft auto|red dead|cyberpunk|skyrim|elden ring|zelda", "open"),
    (r"clash|age of empires|civilization|starcraft", "strategy"),
    (r"resident evil|last of us|dead by daylight|outlast", "survival"),
    (r"street fighter|tekken|mortal kombat|smash bros", "fighting"),
    (r"pac-?man|candy crush|tetris|subway surfers|temple run|among us", "puzzle"),
    (r"mario|sonic|celeste|hollow knight|crash bandicoot", "platform"),
    (r"pok[eé]mon|final fantasy|genshin", "rpg"),
    (r"spider-?man|batman|arkham", "action"),
]

# -------------------------------------------------------------------------------------------------------------
# The cast. "why" gives each character's side of a trait; "arc" is four chapters, unlocked by hours played.
CHARACTERS = [
    {"id": "arthur", "plays": r"red dead", "name": "Arthur Morgan", "game": "Red Dead Redemption 2",
     "story": "Sunset to sunrise: an outlaw's road to redemption",
     "genres": {"open": 1.0, "adventure": 0.6, "shooter": 0.3, "action": 0.3},
     "traits": {"grit": 80, "loyalty": 90, "curiosity": 40, "night": 60, "dedication": 70},
     "why": {"loyalty": "Arthur rides for the people he cares about, no matter what.",
             "grit": "Arthur never quits a hard job halfway.",
             "night": "Arthur does his best thinking by the campfire.",
             "dedication": "Arthur fills his journal one long day at a time.",
             "curiosity": "Arthur can't pass a trail without seeing where it leads."},
     "arc": [("Riding with the gang", "You're learning the land and finding your place in it."),
             ("Questions on the trail", "The hours add up, and you start choosing your own way to play."),
             ("Your own code", "You know what you like and you stick to it, whatever anyone says."),
             ("Redemption", "The long road is behind you. This is the legend you've written.")]},
    {"id": "kratos", "plays": r"god of war", "name": "Kratos", "game": "God of War",
     "story": "The axe always comes back: power learning control",
     "genres": {"action": 1.0, "adventure": 0.5, "rpg": 0.3},
     "traits": {"grit": 95, "loyalty": 70, "curiosity": 30, "night": 40, "dedication": 75},
     "why": {"grit": "Kratos meets every fight head on and keeps going.",
             "dedication": "Kratos finishes every journey he starts.",
             "loyalty": "Kratos guards what is his with everything he has.",
             "night": "Kratos walks through the darkest realms without slowing down.",
             "curiosity": "Even Kratos stops to read the runes."},
     "arc": [("Raw power", "You hit hard and learn fast. Every fight teaches you something."),
             ("The long journey", "You're in it for the long haul now, realm after realm."),
             ("Restraint", "You've learned when to swing and when to wait. That's real strength."),
             ("The wise warrior", "Power and patience, both mastered. Others learn from how you play.")]},
    {"id": "lara", "plays": r"tomb raider", "name": "Lara Croft", "game": "Tomb Raider",
     "story": "Torchlight and a spinning compass: from survivor to explorer",
     "genres": {"adventure": 1.0, "action": 0.5, "platform": 0.4, "survival": 0.3},
     "traits": {"grit": 65, "loyalty": 35, "curiosity": 92, "night": 45, "dedication": 55},
     "why": {"curiosity": "Lara can't leave a tomb unexplored.",
             "grit": "Lara climbs one more ledge when anyone else would turn back.",
             "dedication": "Lara's expeditions take months, and she sees each one through.",
             "night": "Lara does some of her best work by torchlight.",
             "loyalty": "Lara always returns to the mystery that started it all."},
     "arc": [("Shipwrecked", "Everything's new. You're finding your feet and your favourite games."),
             ("Survivor", "You've made it through the hard parts. Now you look for more."),
             ("Explorer", "New worlds call and you answer. Few corners stay unexplored for long."),
             ("Legend", "You've seen more worlds than most players ever will.")]},
    {"id": "geralt", "plays": r"witcher", "name": "Geralt of Rivia", "game": "The Witcher 3",
     "story": "Silver under a changing moon: a hunter on the path",
     "genres": {"rpg": 1.0, "open": 0.8, "action": 0.4},
     "traits": {"grit": 80, "loyalty": 60, "curiosity": 60, "night": 88, "dedication": 95},
     "why": {"dedication": "Geralt has spent a lifetime mastering his craft.",
             "night": "Geralt works best when the moon is up.",
             "grit": "Geralt takes every contract to the very end.",
             "curiosity": "Geralt never turns down a strange new contract.",
             "loyalty": "Geralt always comes back for the people who matter."},
     "arc": [("Contract taken", "You've picked up your first jobs. The path is just beginning."),
             ("On the path", "Town after town, game after game, you keep moving forward."),
             ("Master of the craft", "You know your games inside out. Hard fights don't scare you."),
             ("The White Wolf", "Your name carries weight now. The path made you who you are.")]},
    {"id": "aloy", "plays": r"horizon (zero|forbidden)", "name": "Aloy", "game": "Horizon Forbidden West",
     "story": "Draw, aim, release: an outcast who sees what others miss",
     "genres": {"open": 0.9, "rpg": 0.6, "action": 0.5, "adventure": 0.5},
     "traits": {"grit": 60, "loyalty": 45, "curiosity": 88, "night": 35, "dedication": 60},
     "why": {"curiosity": "Aloy wants to know how every machine works.",
             "dedication": "Aloy trains until every shot lands.",
             "grit": "Aloy faces machines ten times her size and stands her ground.",
             "loyalty": "Aloy keeps coming back to the people she calls family.",
             "night": "Aloy reads the stars as well as the land."},
     "arc": [("Outcast", "You're starting out on your own, finding your way."),
             ("The Proving", "You've shown what you can do. New lands open up."),
             ("Seeker", "You chase answers across every world you play."),
             ("Savior", "You know these worlds better than anyone. Others follow your lead.")]},
    {"id": "ezio", "plays": r"assassin'?s creed", "name": "Ezio Auditore", "game": "Assassin's Creed II",
     "story": "A falling feather: the leap of faith",
     "genres": {"stealth": 1.0, "open": 0.7, "adventure": 0.6, "action": 0.4},
     "traits": {"grit": 60, "loyalty": 75, "curiosity": 60, "night": 80, "dedication": 65},
     "why": {"night": "Ezio moves across the rooftops after dark.",
             "loyalty": "Ezio's family and his creed always come first.",
             "curiosity": "Ezio has climbed every tower in sight.",
             "grit": "Ezio waits as long as it takes for the perfect moment.",
             "dedication": "Ezio spent a lifetime becoming a master."},
     "arc": [("Young blood", "You're quick and fearless, still learning the ropes."),
             ("Apprentice", "You're picking up the skills that matter, one city at a time."),
             ("Master", "You move through your games like you own the rooftops."),
             ("Mentor", "You've done it all. Now your play style is the one to learn from.")]},
    {"id": "shepard", "plays": r"mass effect", "name": "Commander Shepard", "game": "Mass Effect",
     "story": "A ship in orbit: a commander charting the galaxy",
     "genres": {"strategy": 1.0, "rpg": 0.8, "shooter": 0.4},
     "traits": {"grit": 70, "loyalty": 70, "curiosity": 70, "night": 50, "dedication": 85},
     "why": {"dedication": "Shepard sees every mission through to the end.",
             "loyalty": "Shepard never leaves the crew behind.",
             "curiosity": "Shepard scans every planet on the galaxy map.",
             "grit": "Shepard makes the hard calls and lives with them.",
             "night": "Shepard keeps watch through the night shift."},
     "arc": [("New recruit", "You've just come aboard. Every system on the map is new."),
             ("Commander", "You're calling the shots now, and you're good at it."),
             ("Leader of the crew", "Your games feel like a crew you know by heart."),
             ("Hero of the galaxy", "You've charted the whole map. Your story is told across the stars.")]},
    {"id": "alex", "plays": r"fifa|\bea (sports )?fc\b", "name": "Alex Hunter", "game": "FIFA 17: The Journey",
     "story": "The ball finds the net: from academy hopeful to star",
     "genres": {"sports": 1.0, "racing": 0.4},
     "traits": {"grit": 55, "loyalty": 85, "curiosity": 30, "night": 40, "dedication": 65},
     "why": {"loyalty": "Alex sticks with his club through every season.",
             "dedication": "Alex trains every day to earn his place.",
             "grit": "Alex plays the full ninety minutes and then some.",
             "night": "Alex lives for the floodlit evening match.",
             "curiosity": "Alex is always learning a new move."},
     "arc": [("Academy hopeful", "Boots on and ready. Your first matches are in the book."),
             ("First-team debut", "You're getting game time and getting better every week."),
             ("Matchday star", "You're the one everyone watches when it counts."),
             ("Club legend", "Seasons of play behind you. Your name is on the wall.")]},
    {"id": "price", "plays": r"call of duty|\bcod\b|modern warfare|warzone", "name": "Captain Price", "game": "Call of Duty: Modern Warfare",
     "story": "A scope finding its mark: the veteran who never misses",
     "genres": {"shooter": 1.0, "action": 0.5, "strategy": 0.2},
     "traits": {"grit": 70, "loyalty": 80, "curiosity": 35, "night": 82, "dedication": 70},
     "why": {"night": "Price runs his best operations after dark.",
             "loyalty": "Price trusts his squad and his favourite gear, every time.",
             "grit": "Price holds the line, however long it takes.",
             "dedication": "Price has more hours on the field than anyone.",
             "curiosity": "Price studies every new map before he drops in."},
     "arc": [("Boots on the ground", "First drops done. You're learning the maps and your loadout."),
             ("Squad leader", "Your squad knows they can count on you."),
             ("Veteran", "You read every match before it starts."),
             ("Task force legend", "Hundreds of drops later, you're the one people want on their team.")]},
    {"id": "steve", "plays": r"minecraft", "name": "Steve", "game": "Minecraft",
     "story": "Pickaxe meets block: one world, built piece by piece",
     "genres": {"sandbox": 1.0, "survival": 0.6, "adventure": 0.3},
     "traits": {"grit": 75, "loyalty": 88, "curiosity": 65, "night": 50, "dedication": 82},
     "why": {"loyalty": "Steve builds one world and keeps coming back to it.",
             "dedication": "Steve's builds take hundreds of hours.",
             "grit": "Steve can mine for hours without stopping.",
             "curiosity": "Steve always wants to know what's in the next cave.",
             "night": "Steve keeps building long after the sun goes down."},
     "arc": [("The first night", "You've got your first tools. Night is coming and you're ready."),
             ("Builder", "Your world is taking shape, one block at a time."),
             ("Deep explorer", "You've been to the depths and back with stories to tell."),
             ("World shaper", "Whole worlds carry your mark now.")]},
    {"id": "ellie", "plays": r"last of us", "name": "Ellie", "game": "The Last of Us",
     "story": "Fireflies in the dark: holding on to hope",
     "genres": {"survival": 1.0, "adventure": 0.7, "action": 0.4, "stealth": 0.3},
     "traits": {"grit": 72, "loyalty": 60, "curiosity": 55, "night": 75, "dedication": 55},
     "why": {"night": "Ellie keeps going when the world goes dark.",
             "grit": "Ellie never gives up, however rough it gets.",
             "curiosity": "Ellie reads every comic and checks every room.",
             "loyalty": "Ellie stays with the people she trusts.",
             "dedication": "Ellie sees the whole journey through."},
     "arc": [("Wide-eyed", "Everything is new and a little dangerous. You're in."),
             ("Learning to survive", "You've found your rhythm in tough games."),
             ("Hardened", "Very little can surprise you now."),
             ("Holding on to hope", "A long road travelled, and you're still here, still playing.")]},
    # ---- the popular ones
    {"id": "mario", "plays": r"mario", "name": "Mario", "game": "Super Mario", "short": "Mario",
     "story": "A spinning coin and a perfect jump: a hero who never gives up",
     "genres": {"platform": 1.0, "racing": 0.4, "sports": 0.3, "puzzle": 0.3},
     "traits": {"grit": 45, "loyalty": 75, "curiosity": 70, "night": 25, "dedication": 60},
     "why": {"loyalty": "Mario has saved the same kingdom for decades and never thinks twice.",
             "curiosity": "Mario will try anything: karts, tennis, parties, golf.",
             "dedication": "Mario keeps coming back, game after game.",
             "grit": "Mario gets straight back up after every missed jump.",
             "night": "Even Mario has to get through the haunted houses."},
     "arc": [("World 1-1", "The first jumps. Everything is bright and new."),
             ("Through the castles", "You've cleared the early worlds and the levels are getting tougher."),
             ("Star collector", "Secrets, shortcuts, hidden stars: you find them all."),
             ("Hero of the kingdom", "Every world cleared. The kingdom knows your name.")]},
    {"id": "sonic", "plays": r"sonic", "name": "Sonic the Hedgehog", "game": "Sonic", "short": "Sonic",
     "story": "Round the loop at full speed: never standing still",
     "genres": {"platform": 0.9, "racing": 1.0, "action": 0.3},
     "traits": {"grit": 25, "loyalty": 45, "curiosity": 75, "night": 40, "dedication": 45},
     "why": {"curiosity": "Sonic is always racing off to the next zone.",
             "grit": "Sonic plays at full speed, every second counts.",
             "loyalty": "Sonic always comes back for his friends.",
             "night": "Sonic runs through night zones as fast as day ones.",
             "dedication": "Sonic has been running for over thirty years."},
     "arc": [("First dash", "You're off the line and picking up speed."),
             ("Gotta go fast", "You've found your rhythm, zone after zone."),
             ("Breaking the sound barrier", "Few can keep up with you now."),
             ("Fastest thing alive", "Speed is your signature. Nobody catches you.")]},
    {"id": "link", "plays": r"zelda", "name": "Link", "game": "The Legend of Zelda", "short": "Link",
     "story": "Hearts filling one by one: a quiet hero who grows into a legend",
     "genres": {"adventure": 1.0, "open": 0.9, "rpg": 0.5, "puzzle": 0.3},
     "traits": {"grit": 65, "loyalty": 60, "curiosity": 95, "night": 35, "dedication": 75},
     "why": {"curiosity": "Link climbs every mountain just to see what's on top.",
             "dedication": "Link finds every shrine, every heart, every secret.",
             "grit": "Link takes on the hardest dungeons alone.",
             "loyalty": "Link returns to the same land and the same quest, again and again.",
             "night": "Link knows the land changes after dark."},
     "arc": [("The awakening", "You've just woken up in a big, open world."),
             ("Into the wild", "You're cooking, climbing and exploring every corner."),
             ("Hero of the land", "The dungeons fall one by one."),
             ("Legend", "You've seen it all. Your story is told for ages.")]},
    {"id": "pikachu", "plays": r"pok[eé]mon", "name": "Pikachu", "game": "Pokémon", "short": "Pikachu",
     "story": "A spark that never runs out: the most loyal partner",
     "genres": {"rpg": 1.0, "adventure": 0.4, "puzzle": 0.3},
     "traits": {"grit": 40, "loyalty": 95, "curiosity": 55, "night": 25, "dedication": 70},
     "why": {"loyalty": "Pikachu never leaves its trainer's side.",
             "dedication": "Pikachu trains for every badge.",
             "curiosity": "Pikachu is always ready for a new region.",
             "grit": "Pikachu keeps battling even when the type matchup is bad.",
             "night": "Pikachu lights up the dark."},
     "arc": [("First partner", "Your journey has just started. Pick your path."),
             ("Gym challenger", "Badges are adding up. You're getting stronger."),
             ("Champion's partner", "You've beaten the best and earned your place."),
             ("Legendary bond", "Partners like this are rare. This is yours.")]},
    {"id": "chief", "plays": r"\bhalo\b", "name": "Master Chief", "game": "Halo", "short": "Chief",
     "story": "Shields drop and recharge: the soldier who keeps standing",
     "genres": {"shooter": 1.0, "action": 0.5, "strategy": 0.2},
     "traits": {"grit": 82, "loyalty": 88, "curiosity": 35, "night": 50, "dedication": 85},
     "why": {"loyalty": "Chief sticks with one mission until it's done.",
             "grit": "Chief's shields go down, come back, and he keeps pushing.",
             "dedication": "Chief has more hours in combat than anyone.",
             "night": "Chief fights in any light.",
             "curiosity": "Chief checks every corner of a new map."},
     "arc": [("Out of cryo", "You've woken up and the fight is already on."),
             ("Back in the fight", "You're learning every weapon and every map."),
             ("Spartan", "Steady, precise, hard to put down."),
             ("Legend of the war", "Your record speaks for itself.")]},
    {"id": "cj", "plays": r"san andreas|\bgta ?(sa|iii|3|vc|vice city|iv|4)\b", "name": "CJ", "game": "GTA: San Andreas", "short": "CJ",
     "story": "A lowrider bouncing under the palms: back on the block",
     "genres": {"open": 1.0, "action": 0.5, "racing": 0.4, "shooter": 0.3},
     "traits": {"grit": 55, "loyalty": 78, "curiosity": 60, "night": 80, "dedication": 60},
     "why": {"night": "CJ's city comes alive after dark.",
             "loyalty": "CJ always rides for his family and his street.",
             "curiosity": "CJ has driven every road in the state.",
             "grit": "CJ keeps going, however many times it all goes wrong.",
             "dedication": "CJ built his name from nothing, one job at a time."},
     "arc": [("Back in the neighbourhood", "You've just got back. Time to find your feet."),
             ("Respect earned", "People know your name around here now."),
             ("Running the city", "Every road and every corner is yours."),
             ("King of the streets", "From nothing to the top. The whole state knows you.")]},
    {"id": "spidey", "plays": r"spider-?man", "name": "Spider-Man", "game": "Marvel's Spider-Man", "short": "Spider-Man",
     "story": "A web line swinging between the towers: the city's guardian",
     "genres": {"action": 1.0, "open": 0.9, "adventure": 0.4},
     "traits": {"grit": 55, "loyalty": 70, "curiosity": 65, "night": 72, "dedication": 60},
     "why": {"night": "Spider-Man patrols the city long after everyone's asleep.",
             "loyalty": "Spider-Man looks after his city and his people.",
             "curiosity": "Spider-Man swings to every corner of the map.",
             "grit": "Spider-Man gets back up every single time.",
             "dedication": "Spider-Man juggles everything and still shows up."},
     "arc": [("Friendly neighbourhood", "Your first swings across the city."),
             ("Swinging higher", "You're quicker, bolder and seeing more of the city."),
             ("Protector of the city", "When trouble starts, people know you'll show up."),
             ("Hero of New York", "The whole skyline is your home now.")]},
    {"id": "batman", "plays": r"batman|arkham", "name": "Batman", "game": "Batman: Arkham", "short": "Batman",
     "story": "A searchlight in the sky and a line to the rooftops: the watcher of the night",
     "genres": {"action": 1.0, "stealth": 0.9, "adventure": 0.4, "open": 0.3},
     "traits": {"grit": 78, "loyalty": 70, "curiosity": 55, "night": 95, "dedication": 78},
     "why": {"night": "Batman does all his work at night.",
             "grit": "Batman never stops until the case is closed.",
             "dedication": "Batman has trained his whole life for this.",
             "loyalty": "Batman guards one city, always.",
             "curiosity": "Batman investigates every clue."},
     "arc": [("First night out", "You're new to the rooftops. The city is watching."),
             ("Protector of the streets", "You know the alleys and the rooftops now."),
             ("World's greatest detective", "Nothing gets past you."),
             ("Legend of the night", "The city sleeps better because of you.")]},
    {"id": "cloud", "plays": r"final fantasy", "name": "Cloud Strife", "game": "Final Fantasy VII", "short": "Cloud",
     "story": "A glowing orb beside a great blade: a soldier finding who he really is",
     "genres": {"rpg": 1.0, "action": 0.6, "adventure": 0.3},
     "traits": {"grit": 85, "loyalty": 65, "curiosity": 40, "night": 60, "dedication": 90},
     "why": {"dedication": "Cloud sees the longest journeys all the way through.",
             "grit": "Cloud never backs down from a boss fight.",
             "loyalty": "Cloud always comes through for his party.",
             "night": "Cloud's city never really sleeps.",
             "curiosity": "Cloud keeps uncovering more of his own story."},
     "arc": [("Mercenary for hire", "Your first jobs. Just getting started."),
             ("Party assembled", "You've found your favourites and you stick with them."),
             ("Limit break", "Your skill has hit a new level."),
             ("True self", "You know who you are as a player. That's the real ending.")]},
    {"id": "leon", "plays": r"resident evil", "name": "Leon S. Kennedy", "game": "Resident Evil 4", "short": "Leon",
     "story": "A flashlight sweeping the dark: calm under pressure",
     "genres": {"survival": 1.0, "shooter": 0.5, "action": 0.5},
     "traits": {"grit": 75, "loyalty": 60, "curiosity": 50, "night": 88, "dedication": 60},
     "why": {"night": "Leon goes into the dark when everyone else runs.",
             "grit": "Leon keeps his cool however bad it gets.",
             "loyalty": "Leon always gets his people out.",
             "curiosity": "Leon checks every room, even the scary ones.",
             "dedication": "Leon has survived every outbreak there is."},
     "arc": [("Rookie's first day", "A rough start, but you're still standing."),
             ("Survivor", "You've learned to handle whatever comes through the door."),
             ("Agent", "Calm, quick and always prepared."),
             ("Legend of survival", "Nothing scares you any more.")]},
    {"id": "jett", "plays": r"valorant", "name": "Jett", "game": "Valorant", "short": "Jett",
     "story": "A gust of wind and three blades: quick in, quick out",
     "genres": {"shooter": 1.0, "action": 0.3},
     "traits": {"grit": 35, "loyalty": 75, "curiosity": 40, "night": 72, "dedication": 55},
     "why": {"loyalty": "Jett mains one game and gets better at it every round.",
             "night": "Jett's best rounds happen late at night.",
             "dedication": "Jett grinds rank after rank.",
             "grit": "Jett plays sharp, quick matches and goes again.",
             "curiosity": "Jett learns every new map the day it drops."},
     "arc": [("Unrated", "You're learning the maps and the agents."),
             ("Ranking up", "Your aim and timing are getting sharper."),
             ("Duelist", "You take the first fight and you win it."),
             ("Radiant", "Fast, sharp, feared. You're top tier.")]},
    {"id": "pacman", "plays": r"pac-?man", "name": "Pac-Man", "game": "Pac-Man", "short": "Pac-Man",
     "story": "Dot by dot through the maze: the original arcade hero",
     "genres": {"puzzle": 1.0, "platform": 0.4},
     "traits": {"grit": 25, "loyalty": 65, "curiosity": 50, "night": 40, "dedication": 40},
     "why": {"loyalty": "Pac-Man has played the same maze for decades and still loves it.",
             "grit": "Pac-Man plays quick rounds, one more go every time.",
             "curiosity": "Pac-Man always wants to see the next level.",
             "dedication": "Pac-Man has been chasing high scores since 1980.",
             "night": "Pac-Man has been in the arcade lights for a long time."},
     "arc": [("Insert coin", "You've started. The first dots are gone."),
             ("Level up", "The maze is speeding up and so are you."),
             ("High score", "Your name is at the top of the board."),
             ("Arcade legend", "A true classic, just like you.")]},
    {"id": "ryu", "plays": r"street fighter", "name": "Ryu", "game": "Street Fighter", "short": "Ryu",
     "story": "Energy gathers, then flies: the endless road of training",
     "genres": {"fighting": 1.0, "action": 0.5, "sports": 0.2},
     "traits": {"grit": 70, "loyalty": 88, "curiosity": 30, "night": 55, "dedication": 82},
     "why": {"loyalty": "Ryu has mastered one style and keeps polishing it.",
             "dedication": "Ryu trains every day, for its own sake.",
             "grit": "Ryu goes round after round without giving in.",
             "night": "Ryu trains from sunrise to well after dark.",
             "curiosity": "Ryu travels the world looking for strong opponents."},
     "arc": [("White belt", "Learning the basics, one combo at a time."),
             ("The wandering warrior", "You're testing yourself against tougher opponents."),
             ("Master of the fight", "Your timing and reads are on another level."),
             ("The road never ends", "Mastered, and still training. That's the way.")]},
    # ---- more, December 2026
    {"id": "trevor", "name": "Trevor Philips", "game": "Grand Theft Auto V", "short": "Trevor", "plays": r"\bgta ?(v|5)\b|grand theft auto (v|5)\b|\bgta5\b",
     "story": "A plane looping over the desert: pure, loud chaos",
     "genres": {"open": 1.0, "action": 0.6, "shooter": 0.4, "racing": 0.3},
     "traits": {"grit": 80, "loyalty": 60, "curiosity": 70, "night": 92, "dedication": 65},
     "why": {"night": "Trevor never sleeps, and neither do his plans.",
             "grit": "Trevor goes all in, every single time.",
             "curiosity": "Trevor will try anything once. Usually twice.",
             "loyalty": "Trevor never forgets a friend, or anyone who crossed one.",
             "dedication": "Trevor gives a hundred and ten percent to everything, especially the bad ideas."},
     "arc": [("Fresh off the trailer", "Just getting started, and already causing trouble."),
             ("Desert storm", "Your sessions are getting longer and wilder."),
             ("Unstoppable", "Nothing slows you down any more."),
             ("Legend of Los Santos", "Everyone knows your name. Some of them are scared of it.")]},
    {"id": "franklin", "name": "Franklin Clinton", "game": "Grand Theft Auto V", "short": "Franklin", "plays": r"\bgta ?(v|5)\b|grand theft auto (v|5)\b|\bgta5\b",
     "story": "Highway lights rushing past: making his way up",
     "genres": {"open": 1.0, "racing": 0.8, "action": 0.5},
     "traits": {"grit": 60, "loyalty": 82, "curiosity": 50, "night": 55, "dedication": 70},
     "why": {"loyalty": "Franklin sticks with his crew and his city.",
             "dedication": "Franklin works his way up, one job at a time.",
             "grit": "Franklin keeps his cool and finishes the job.",
             "night": "Franklin takes the long drive home through the city lights.",
             "curiosity": "Franklin always wants to see what's past the hills."},
     "arc": [("Repo man", "Small jobs, big dreams. You're just getting going."),
             ("Moving up", "New car, new house, new respect."),
             ("Big score", "You've pulled off the jobs everyone talks about."),
             ("Top of the hills", "You made it, and you did it your way.")]},
    {"id": "kirito", "name": "Kirito", "game": "Sword Art Online", "short": "Kirito", "plays": r"sword art online|\bsao\b",
     "story": "Two blades and a health bar: the player who never logs out",
     "genres": {"rpg": 1.0, "action": 0.6},
     "traits": {"grit": 80, "loyalty": 88, "curiosity": 45, "night": 85, "dedication": 95},
     "why": {"dedication": "Kirito clears floor after floor without stopping.",
             "loyalty": "Kirito sticks with one world until it's beaten.",
             "night": "Kirito's best runs happen deep into the night.",
             "grit": "Kirito takes on bosses solo when he has to.",
             "curiosity": "Kirito explores every dungeon before the boss."},
     "arc": [("Logged in", "Your first floors. The world is huge."),
             ("Solo player", "You've learned to handle hard fights on your own."),
             ("Front-line clearer", "You're one of the best players around."),
             ("The Black Swordsman", "A legend of the game. Everyone knows your name.")]},
    {"id": "kelly", "name": "Kelly", "game": "Free Fire", "short": "Kelly", "plays": r"free ?fire",
     "story": "Parachute down, sprint for the zone",
     "genres": {"shooter": 1.0, "action": 0.4},
     "traits": {"grit": 30, "loyalty": 88, "curiosity": 30, "night": 62, "dedication": 55},
     "why": {"loyalty": "Kelly sticks with her squad and her game.",
             "grit": "Kelly plays quick, sharp matches and drops right back in.",
             "night": "Kelly's late-night matches are her best.",
             "dedication": "Kelly grinds rank after rank.",
             "curiosity": "Kelly lands somewhere new every match."},
     "arc": [("First drop", "You've landed. Time to learn the map."),
             ("Squad up", "You know your loadout and your squad knows you."),
             ("Booyah", "Wins are coming more often now."),
             ("Grandmaster", "Fast, fearless, top of the leaderboard.")]},
    {"id": "jin", "name": "Jin Sakai", "game": "Ghost of Tsushima", "short": "Jin", "plays": r"ghost of tsushima",
     "story": "Leaves on the wind: the samurai who became a ghost",
     "genres": {"open": 0.8, "action": 0.8, "stealth": 0.6, "adventure": 0.5},
     "traits": {"grit": 72, "loyalty": 82, "curiosity": 60, "night": 45, "dedication": 72},
     "why": {"loyalty": "Jin protects his island and his people above all.",
             "grit": "Jin stands his ground, however many come.",
             "dedication": "Jin has trained his whole life with the blade.",
             "curiosity": "Jin follows the wind to every corner of the island.",
             "night": "Jin moves like a ghost after dark."},
     "arc": [("The samurai", "You're learning the old ways."),
             ("Following the wind", "Every corner of the island is calling."),
             ("The ghost", "You've found your own way to fight."),
             ("Legend of the island", "Songs are sung about you now.")]},
    {"id": "drake", "name": "Nathan Drake", "game": "Uncharted", "short": "Drake", "plays": r"uncharted",
     "story": "A dotted line to the X: the treasure hunter",
     "genres": {"adventure": 1.0, "action": 0.6, "shooter": 0.4, "platform": 0.3},
     "traits": {"grit": 55, "loyalty": 55, "curiosity": 85, "night": 50, "dedication": 50},
     "why": {"curiosity": "Drake can't resist a map with an X on it.",
             "grit": "Drake keeps climbing, even when the wall is falling.",
             "loyalty": "Drake always comes back for his friends.",
             "night": "Drake does some of his best digging after dark.",
             "dedication": "Drake has spent years chasing the same legend."},
     "arc": [("First clue", "A map, a hunch and a lot of climbing ahead."),
             ("Globetrotter", "City to jungle to desert. You've been everywhere."),
             ("Fortune hunter", "You've found what everyone else missed."),
             ("Lost legend found", "The greatest treasure hunter of them all.")]},
]
BY_ID = {c["id"]: c for c in CHARACTERS}


def card(cid):
    """What the app, your Discord card and Friends show for a character you pick as your main."""
    c = BY_ID.get(cid or "")
    return {"id": c["id"], "name": c["name"], "game": c["game"], "story": c["story"]} if c else None


def suggested(game_name):
    """Characters from this game (or its series) first: they're the natural main for it."""
    n = (game_name or "").lower()
    return [c["id"] for c in CHARACTERS if n and c.get("plays") and re.search(c["plays"], n)]


# -------------------------------------------------------------------------------------------------------------
def kinds_of(name, genres):
    """Kinds of game ('open', 'shooter'...) from a game's genre text, or from its name if it has none."""
    text = (genres or "").lower()
    found = [k for k, rx in GENRE_WORDS if re.search(rx, text)]
    if not found:
        n = (name or "").lower()
        found = [k for rx, k in KNOWN if re.search(rx, n)]
    return found[:3]


def short(char):
    return char.get("short") or ("Shepard" if char["id"] == "shepard" else char["name"].split()[0])


def _hours(secs):
    return secs / 3600.0


def fmt_time(secs):
    m = int(round(secs / 60.0))
    if m < 60:
        return "%d min" % m
    h, m = divmod(m, 60)
    return "%dh %02dm" % (h, m) if m else "%dh" % h


def profile(sessions, local=time.localtime):
    """Numbers and traits from the journal."""
    total = sum(s["secs"] for s in sessions)
    per_game, kinds, nights, names, name_kinds = {}, {}, 0.0, {}, {}
    longest = None
    for s in sessions:
        key = s.get("uid") or s.get("name")
        per_game[key] = per_game.get(key, 0) + s["secs"]
        names[key] = s.get("name") or key
        ks = kinds_of(s.get("name"), s.get("genres"))
        if ks:
            name_kinds.setdefault(s.get("name") or "", ks)
        for k in ks:
            kinds[k] = kinds.get(k, 0) + s["secs"] / len(ks)
        # time played between 10 pm and 5 am, counted in 15-minute steps
        t = s["start"]
        while t < s["start"] + s["secs"]:
            step = min(900, s["start"] + s["secs"] - t)
            if local(t).tm_hour >= 22 or local(t).tm_hour < 5:
                nights += step
            t += step
        if not longest or s["secs"] > longest["secs"]:
            longest = s
    if not total:
        return None
    top_key = max(per_game, key=per_game.get)
    avg = total / len(sessions)
    kind_share = {k: v / total for k, v in kinds.items()}
    traits = {
        "grit": min(100, avg / (2.5 * 3600) * 70 + longest["secs"] / (5 * 3600) * 30),
        "loyalty": min(100, per_game[top_key] / total * 100),
        "curiosity": min(100, len(per_game) / 8.0 * 70 + len(kinds) / 6.0 * 30),
        "night": min(100, nights / total * 200),
        "dedication": min(100, math.log1p(_hours(total)) / math.log1p(200) * 100),
    }
    per_name = {}
    for s_ in sessions:
        per_name[s_.get("name") or ""] = per_name.get(s_.get("name") or "", 0) + s_["secs"]
    return {
        "per_name": per_name, "name_kinds": name_kinds,
        "total": total, "sessions": len(sessions), "games": len(per_game), "avg": avg,
        "longest": {"name": longest.get("name"), "secs": longest["secs"]},
        "top": {"name": names[top_key], "secs": per_game[top_key], "share": per_game[top_key] / total},
        "night_share": nights / total, "kinds": kind_share,
        "first": {"name": min(sessions, key=lambda s: s["start"]).get("name"),
                  "start": min(s["start"] for s in sessions)},
        "traits": {k: round(v) for k, v in traits.items()},
    }


def franchise_share(char, prof):
    """How much of your time goes to this character's own games."""
    rx = char.get("plays")
    if not rx:
        return 0.0
    return sum(v for n, v in prof["per_name"].items() if re.search(rx, n.lower())) / prof["total"]


def score(char, prof):
    """0-1: how well the character fits. Playing their own games counts most, then kinds of games, then traits."""
    return min(0.98, _base_score(char, prof) + 0.22 * franchise_share(char, prof))


def _base_score(char, prof):
    w = char["genres"]
    genre_fit = sum(prof["kinds"].get(k, 0) * v for k, v in w.items()) / max(w.values())
    gap = sum(abs(prof["traits"][t] - char["traits"][t]) for t in TRAITS) / (100.0 * len(TRAITS))
    trait_fit = 1 - gap
    if not prof["kinds"]:                       # no idea what kinds of games: traits decide
        return trait_fit
    return 0.55 * genre_fit + 0.45 * trait_fit


def _why(char, prof):
    lines = []
    f = franchise_share(char, prof)
    if f >= 0.1:
        lines.append({"trait": "genre", "text": "%d%% of your playtime is in %s's own world: %s." % (
            round(f * 100), short(char), char["game"])})
    kinds = sorted(prof["kinds"].items(), key=lambda kv: -kv[1])
    shared = [(k, v) for k, v in kinds if k in char["genres"]][:2]
    if shared:
        names = " and ".join(GENRE_NAMES[k] for k, _ in shared)
        pct = round(sum(v for _, v in shared) * 100)
        lines.append({"trait": "genre", "text": "%d%% of your playtime goes to %s games, the kind of world %s "
                      "lives in." % (pct, names, short(char))})
    t = prof["traits"]
    # the traits that matter most for this character, where you're strong too
    ranked = sorted(TRAITS, key=lambda k: -(char["traits"][k] * (t[k] + 10)))
    facts = {
        "grit": "Your sessions last %s on average, and your longest ran %s in %s." % (
            fmt_time(prof["avg"]), fmt_time(prof["longest"]["secs"]), prof["longest"]["name"]),
        "loyalty": "%d%% of all your playtime went to %s." % (round(prof["top"]["share"] * 100), prof["top"]["name"]),
        "curiosity": "You've played %d different game%s across %d kind%s of game." % (
            prof["games"], "" if prof["games"] == 1 else "s", len(prof["kinds"]) or 1,
            "" if len(prof["kinds"]) <= 1 else "s"),
        "night": "%d%% of your play happens between 10 pm and 5 am." % round(prof["night_share"] * 100),
        "dedication": "You've put in %s across %d session%s." % (
            fmt_time(prof["total"]), prof["sessions"], "" if prof["sessions"] == 1 else "s"),
    }
    # if their own world is mostly your top game, the loyalty line would only repeat it
    rx = char.get("plays")
    if f >= 0.1 and rx and re.search(rx, (prof["top"]["name"] or "").lower()):
        ranked = [k for k in ranked if k != "loyalty"]
        lines[0]["text"] += " " + char["why"]["loyalty"]
    for k in ranked[:2]:
        lines.append({"trait": k, "text": facts[k] + " " + char["why"][k]})
    return lines


def _arc(char, prof):
    h = _hours(prof["total"])
    stage = max(i for i, x in enumerate(ARC_HOURS) if h >= x)
    chapters = []
    for i, (title, text) in enumerate(char["arc"]):
        chapters.append({"n": i + 1, "title": title, "text": text, "from_hours": ARC_HOURS[i],
                         "state": "done" if i < stage else "now" if i == stage else "next"})
    nxt = ARC_HOURS[stage + 1] if stage + 1 < len(ARC_HOURS) else None
    progress = 1.0 if nxt is None else (h - ARC_HOURS[stage]) / (nxt - ARC_HOURS[stage])
    return {"stage": stage + 1, "chapters": chapters, "progress": round(min(1, progress), 3),
            "next_in": None if nxt is None else fmt_time((nxt - h) * 3600),
            "began": {"name": prof["first"]["name"], "start": prof["first"]["start"]}}


def character_dna(sessions, local=time.localtime):
    total = sum(s["secs"] for s in sessions)
    if total < READY_MINUTES * 60:
        return {"ready": False, "minutes": int(total // 60), "need": READY_MINUTES}
    prof = profile(sessions, local)
    ranked = sorted(CHARACTERS, key=lambda c: -score(c, prof))
    best = ranked[0]
    show = sorted(TRAITS, key=lambda k: -best["traits"][k])[:3]
    for_you, predicted = suggestions(prof, best)
    return {
        "ready": True,
        "character": {"id": best["id"], "name": best["name"], "game": best["game"], "story": best["story"],
                      "short": short(best)},
        "match": round(score(best, prof) * 100),
        "traits": [{"key": k, "label": TRAITS[k], "you": prof["traits"][k], "them": best["traits"][k]} for k in show],
        "why": _why(best, prof),
        "arc": _arc(best, prof),
        "close": [{"id": c["id"], "name": c["name"], "game": c["game"], "match": round(score(c, prof) * 100)}
                  for c in ranked[1:3]],
        "stats": {"total": fmt_time(prof["total"]), "sessions": prof["sessions"], "games": prof["games"],
                  "top": prof["top"]["name"]},
        "profile": gamer_profile(sessions, prof, local),
        "for_you": for_you,
        "predicted": predicted,
    }


# -------------------------------------------------------------------------------------------------------------
# A closer look at how you play, and games to play next.
import game_catalog                                              # noqa: E402

DAYPARTS = [("morning", 5, 12), ("afternoon", 12, 17), ("evening", 17, 22), ("late night", 22, 29)]
# what each trait leans towards, for the games kosaksi.co predicts you'd like next
TRAIT_KINDS = {
    "night": {"survival": 1.0, "stealth": 0.6},
    "grit": {"rpg": 0.7, "action": 0.6, "fighting": 0.5},
    "curiosity": {"adventure": 0.8, "open": 0.6, "sandbox": 0.6, "puzzle": 0.4},
    "dedication": {"rpg": 0.7, "strategy": 0.7, "sports": 0.4},
    "loyalty": {},
}


def _daypart(hour):
    for name, a, b in DAYPARTS:
        if a <= hour < b or a <= hour + 24 < b:
            return name
    return "late night"


def gamer_profile(sessions, prof, local=time.localtime):
    """The detailed picture: what you play, when, how long, and the tags that describe it."""
    parts, weekend, days = {}, 0.0, set()
    for s in sessions:
        t = s["start"]
        while t < s["start"] + s["secs"]:
            step = min(900, s["start"] + s["secs"] - t)
            lt = local(t)
            parts[_daypart(lt.tm_hour)] = parts.get(_daypart(lt.tm_hour), 0) + step
            if lt.tm_wday >= 5:
                weekend += step
            days.add((lt.tm_year, lt.tm_yday))
            t += step
    total = prof["total"]
    kinds = sorted(prof["kinds"].items(), key=lambda kv: -kv[1])[:5]
    # longest run of days in a row with play
    ordinal = sorted(time.mktime((y, 1, 1, 12, 0, 0, 0, 0, -1)) // 86400 + d for y, d in days)
    streak = best = 0
    prev = None
    for o in ordinal:
        streak = streak + 1 if prev is not None and o - prev == 1 else 1
        best = max(best, streak)
        prev = o
    tr = prof["traits"]
    tags = []
    if prof["night_share"] >= 0.35:
        tags.append(("Night owl", "%d%% of your play is after 10 pm" % round(prof["night_share"] * 100)))
    if prof["avg"] >= 2 * 3600:
        tags.append(("Marathoner", "your sessions average %s" % fmt_time(prof["avg"])))
    elif prof["avg"] <= 40 * 60:
        tags.append(("Quick hitter", "short sessions, %s on average" % fmt_time(prof["avg"])))
    if prof["top"]["share"] >= 0.7:
        tags.append(("Loyalist", "%d%% of your time goes to %s" % (round(prof["top"]["share"] * 100), prof["top"]["name"])))
    if prof["games"] >= 5:
        tags.append(("Explorer", "%d different games played" % prof["games"]))
    if total and weekend / total >= 0.6:
        tags.append(("Weekend warrior", "%d%% of your play is on weekends" % round(weekend / total * 100)))
    if best >= 4:
        tags.append(("On a streak", "%d days in a row" % best))
    if tr["dedication"] >= 70:
        tags.append(("Veteran", "%s played in total" % fmt_time(total)))
    fav = max(parts, key=parts.get) if parts else None
    return {
        "kinds": [{"kind": k, "label": GENRE_NAMES.get(k, k), "share": round(v * 100)} for k, v in kinds],
        "favourite_time": fav,
        "times": [{"part": p, "share": round(parts.get(p, 0) / total * 100) if total else 0} for p, _, _ in DAYPARTS],
        "weekend_share": round(weekend / total * 100) if total else 0,
        "average": fmt_time(prof["avg"]),
        "longest": {"name": prof["longest"]["name"], "time": fmt_time(prof["longest"]["secs"])},
        "streak": best,
        "days": len(days),
        "tags": [{"tag": t, "why": w} for t, w in tags],
    }


def _played(prof):
    return [n for n in prof["per_name"] if n]


def _norm(name):
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _already(game, played):
    """Is this game one you play? Whole-name match, so GTA VI doesn't count as GTA V."""
    n = _norm(game[0])
    for p in played:
        q = _norm(p)
        if q and (n == q or re.search(r"\b%s\b" % re.escape(q), n) or re.search(r"\b%s\b" % re.escape(n), q)):
            return True
    return False


def _card(game, reason, match):
    name, kinds, _, app = game
    out = {"name": name, "kinds": [GENRE_NAMES.get(k, k) for k in kinds], "why": reason, "match": int(match)}
    if app:
        out["poster"] = game_catalog.STEAM_POSTER % app
        out["store"] = game_catalog.STEAM_PAGE % app
    return out


def suggestions(prof, char, n_for_you=6, n_next=4):
    """Games like the ones you play ("for you") and games your character's kind of player moves on to ("next")."""
    played = _played(prof)
    by_name = {p: prof.get("name_kinds", {}).get(p) or kinds_of(p, None) for p in played}
    mine = prof["kinds"]
    scored = []
    for g in game_catalog.CATALOG:
        if _already(g, played):
            continue
        name, kinds, series, _ = g
        # how much it plays like each game you play, weighted by how much you play that game
        best_p, best_sim, best_common = None, 0.0, []
        for p, pk in by_name.items():
            if not pk:
                continue
            common = [k for k in kinds if k in pk]
            sim = len(common) / float(len(set(kinds) | set(pk)))
            weighted = sim * (prof["per_name"].get(p, 0) / prof["total"]) ** 0.5
            if weighted > best_sim:
                best_p, best_sim, best_common = p, weighted, common
        fit = 1.4 * best_sim + 0.4 * sum(mine.get(k, 0) for k in kinds)
        same_series = [p for p in played if series and re.search(series, p.lower())]
        own = bool(char.get("plays") and re.search(char["plays"], name.lower()))
        if same_series:
            fit += 1.0
            reason = "More from the series you play: %s." % same_series[0]
        elif own:
            fit += 0.4
            reason = "%s's own game, and it plays a lot like %s." % (short(char), best_p or (played[0] if played else "yours"))
        elif best_p and best_common:
            reason = "Because you play %s: both are %s." % (best_p, " and ".join(GENRE_NAMES.get(k, k) for k in best_common[:2]))
        else:
            top = sorted(mine, key=lambda k: -mine[k])[:1]
            reason = ("Fits the %s games you play most." % GENRE_NAMES.get(top[0], top[0])) if top else "Popular with players like you."
        scored.append((fit, g, reason))
    scored.sort(key=lambda x: -x[0])
    for_you = [_card(g, r, min(98, 40 + f * 40)) for f, g, r in scored[:n_for_you] if f > 0]
    taken = {c["name"] for c in for_you}
    # predicted next: the character's own kinds of game and the kinds your traits lean towards, a step away
    lean = dict(char["genres"])
    for t, kinds in TRAIT_KINDS.items():
        if prof["traits"].get(t, 0) >= 55:
            for k, w in kinds.items():
                lean[k] = lean.get(k, 0) + w * prof["traits"][t] / 100.0
    nxt = []
    for g in game_catalog.CATALOG:
        name, kinds, series, _ = g
        if name in taken or _already(g, played):
            continue
        own = bool(char.get("plays") and re.search(char["plays"], name.lower()))
        f = sum(lean.get(k, 0) for k in kinds) / max(1, len(kinds)) + (1.0 if own else 0)
        if own:
            reason = "%s's own game: the natural next step for a %s." % (short(char), char["name"])
        else:
            ks = sorted(kinds, key=lambda k: -lean.get(k, 0))
            k = ks[0]
            hot = [t for t, kk in TRAIT_KINDS.items() if k in kk and prof["traits"].get(t, 0) >= 55]
            new = [x for x in ks if x not in mine]
            if hot:
                reason = "Your %s leans towards %s games." % (TRAITS[hot[0]].lower(), GENRE_NAMES.get(k, k))
            elif new:
                reason = "A step into %s, the side of %s you haven't played yet." % (
                    GENRE_NAMES.get(new[0], new[0]), short(char))
            elif len(ks) > 1:
                edge = GENRE_NAMES.get(ks[1], ks[1])
                reason = "%s with %s %s edge, the way %s plays." % (
                    GENRE_NAMES.get(k, k).capitalize(), "an" if edge[0] in "aeiou" else "a", edge, short(char))
            else:
                reason = "Pure %s, %s's home turf." % (GENRE_NAMES.get(k, k), short(char))
        nxt.append((f, g, reason))
    nxt.sort(key=lambda x: -x[0])
    predicted = [_card(g, r, min(95, 35 + f * 40)) for f, g, r in nxt[:n_next]]
    return for_you, predicted
